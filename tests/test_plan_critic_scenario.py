"""The two critics, walked end to end with plan.yml's own shell (DRE-2721).

Unit-green is not live-working. This feature spans two agent stages, a Linear
comment thread that carries the round history between runs, and the promotion
that lets agents start building — so this walk executes the ACTUAL `run:`
blocks read out of plan.yml, with the run's expressions substituted and
`linear_ops.py` / `reconcile.py` replaced by recording stubs. A step that stops
matching the script turns this red rather than failing live on the first epic.

The walk, one method per observable the card asks for:

  1. A plan is SENT BACK by the first critic, with a stated reason, and the
     epic does not reach the CEO on that round.
  2. A revised plan PASSES the first critic and is handed to the second
     critic, in Planning (DRE-5284) — Green Light only after both critics.
  3. Approve means go (DRE-5281): the activate route runs no review. A plan
     whose second critic's newest round on this attempt is a PASS activates
     and promotes; anything else — an old-rule epic approved before both
     critics read it — is handed to the review it missed, with no lane write,
     and nothing promotes until the second critic has passed it.
  4. Two failed rounds and the plan parks for an operator in Triage, with the
     critic's stated reason attached — at both critics (DRE-5276, DRE-5284).
  5. The send-back rate of the second critic is readable out of the thread the
     run wrote, over as many rounds as the epic has had.
  6. A real collision between two epics in flight is caught here and read from
     the critic's own output — and counted apart from one found later.
  7. An epic re-planned from Triage after a previous attempt spent its whole
     budget gets its own revision round, rather than being pushed straight to
     the CEO on the first send-back of the new plan.
  8. The round history the bound is counted from is the PIPELINE's own writes.
     A comment left by anyone else on the epic — the marker line, or the cycle
     boundary — neither spends a budget nor refunds one.
  9. ...and authorship alone is not the credential either. The planner posts
     its plan write-up to this same thread with this same key; a marker or a
     boundary quoted INSIDE that prose records nothing, because the run writes
     every record as a comment of its own and reads back nothing else.
 10. A second critic's review that DIES re-runs itself once, at a higher
     ceiling, with no lane move — and only a SECOND death parks the epic in
     Triage for an operator, naming both dead runs (DRE-3289, DRE-5280).
 11. A SEND-BACK re-plans and re-runs the review itself, whatever the re-plan
     did to the card set; the bound parks in Triage (DRE-3291's shapes, walked
     on the review route since DRE-5281) — and the whole DRE-3257 shape
     (send-back → re-plan → death → retry → pass) reaches Green Light and,
     on one Approve, activation, with no other human move.
 12. A round that found THREE things reports all three in one pass (DRE-3251):
     one marker carrying the first line, a note carrying every finding with
     its cards, and a step output the re-plan's prompt reads as a list.

Run: cd bureau-pipeline && python3 -m pytest tests/test_plan_critic_scenario.py -v
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta

import yaml

ROOT = os.path.join(os.path.dirname(__file__), "..")
SCRIPTS = os.path.join(ROOT, "scripts")
WF = os.path.join(ROOT, ".github", "workflows", "plan.yml")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import plan_critic as pc  # noqa: E402
import plan_seam  # noqa: E402  — DRE-3395's reader, for the seam walk's input
import review_rerun as rr  # noqa: E402
# The three-valued reading of an Actions `if:` that plan.yml's gate tests
# already walk it with (`tests/workflow_walk.py`) — reused, so the review walks
# below ask which outcome a decision REACHES of the same reader, not of a second one.
from workflow_walk import Walk, truth  # noqa: E402

SEAM_FIXTURE = os.path.join(ROOT, "tests", "fixtures",
                            "dre-3164-children-2026-09-05.json")

EPIC = "DRE-2721"
OTHER_EPIC = "DRE-2700"

# Linear's own stamp on every comment the stub records, and the one the
# previous round's charter clock is read off (DRE-4115). Passed to the stub
# through the environment so the walk and the thread it reads agree on it.
STUB_NOW = "2026-09-15T17:43:00.000Z"

# The epics in flight the sight step reads. DRE-2700 is the collision partner:
# it is mid-build on the same file the plan under review hands to a new card.
EPICS_IN_FLIGHT = [
    {"identifier": OTHER_EPIC, "title": "The intake gate", "state": "In Progress"},
    {"identifier": EPIC, "title": "Two critics", "state": "Todo"},
]

# A stub that answers the four linear_ops verbs plan.yml uses on these paths and
# records every write. `comment` appends to the thread, so the NEXT round reads
# the round history the previous one wrote — which is the mechanism the bound
# is built on.
#
# The thread is stored as RECORDS, because who wrote a comment is part of what
# the rail reads: the stub's own writes are the pipeline's, and a comment any
# other person on the epic left is not. `dump-comments` serves bodies or
# records depending on the flag, exactly like the real client.
#
# It is also IMPORTED, not only executed: `review_rerun.py dispatch` reads the
# epic before it asks for the run (DRE-3289), through the read door's Linear
# copy since DRE-9311 (`DOOR_READS_STUB`, which reads through `linear_ops.gql`),
# so the stub has to survive `import linear_ops` — which means the command
# switch sits behind `__main__` and `gql` answers the copy's read by number the
# way Linear does.
LINEAR_STUB = '''#!/usr/bin/env python3
import json, os, sys

EPIC = "DRE-2721"
# Linear's own stamp on a comment, which `dump-comments --with-authors` carries
# (DRE-3754) and the previous round's charter clock is read off (DRE-4115). One
# fixed value: what these walks check is that it ARRIVES, not what it says.
STUB_NOW = os.environ.get("STUB_NOW") or "2026-09-15T17:43:00.000Z"


def thread():
    try:
        with open(os.environ["STUB_THREAD"]) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def log(line):
    with open(os.environ["STUB_LOG"], "a") as f:
        f.write(line + "\\n")


def gql(query, variables=None):
    """The one read the dispatch makes, by number (`door_reads.linear_cards`)
    — an epic, with the planner label that decides the dispatch event."""
    log("gql " + json.dumps(variables or {}, sort_keys=True))
    return {"issues": {"nodes": [{
        "id": "uuid-" + EPIC,
        "identifier": EPIC,
        "title": "Two critics",
        "description": "the approved plan",
        "labels": {"nodes": [{"name": "agent:planner"}, {"name": "repo:bureau-pipeline"}]},
        "children": {"nodes": [{"identifier": "DRE-9001"}]},
    }]}}


# The proof check stamps the proof card through `routing_verdict.stamp_card`
# (DRE-3039), which imports this module and calls these three. A card's own
# verdict is not the epic's thread, so it is logged under its own prefix and
# never appended to the thread a walk reads (DRE-5299).
def comment_bodies(identifier):
    return []


def cmd_comment(identifier, body):
    log("card-verdict " + identifier)


def add_label(identifier, label):
    log("card-mark " + identifier + " " + label)


# The one label `routing_verdict.card_marks` keeps on a proof card (DRE-6225).
NO_CODE_LABEL = "no-code"


def get_issue(identifier, **_):
    """The card read `stamp_card` makes for the title its marks depend on
    (DRE-6225) — answered off the same records `children-detail` serves."""
    records = (json.loads(os.environ["STUB_DETAIL"]) if os.environ.get("STUB_DETAIL")
               else [])
    title = next((r.get("title") for r in records
                  if r.get("identifier") == identifier), identifier)
    return {"identifier": identifier, "title": title}


def main():
    cmd, *args = sys.argv[1:]
    # A body in a file arrives as `--body-file=PATH` (DRE-8758), read here as
    # the real client reads it.
    args = [open(a[len("--body-file="):]).read().rstrip("\\n")
            if a.startswith("--body-file=") else a for a in args]
    if cmd == "dump-comments":
        records = thread()
        if "--with-authors" in args:
            print(json.dumps(records))
        else:
            print(json.dumps([r["body"] for r in records]))
    elif cmd == "comment":
        records = thread() + [{"body": args[1], "authored_by_pipeline": True,
                               "created_at": STUB_NOW}]
        with open(os.environ["STUB_THREAD"], "w") as f:
            json.dump(records, f)
        log("comment " + args[1].replace("\\n", " | "))
    elif cmd == "state":
        log("state " + " ".join(args[1:]))
    elif cmd == "add-label":
        log("add-label " + args[1])
    elif cmd == "remove-label":
        log("remove-label " + args[1])
    elif cmd == "children":
        print(os.environ.get("STUB_KIDS", "4"))
    elif cmd == "children-json":
        # The identifier set the card-set diff is computed over. STUB_CARDS is
        # a comma-separated list so a walk can add or remove one card between
        # the before- and after-snapshots the re-plan sits between.
        cards = os.environ.get("STUB_CARDS", "DRE-9001,DRE-9002").split(",")
        print(json.dumps([{"identifier": c, "body": "", "labels": [],
                           "parent": EPIC} for c in cards if c]))
    elif cmd == "children-detail":
        # The fuller record the routing-verdict stamper reads (DRE-4593). Same
        # card set as `children-json`, with the three fields that read pulls.
        # STUB_DETAIL hands a walk its own records whole — the proof check
        # reads titles, bodies, labels and relations (DRE-5299).
        if os.environ.get("STUB_DETAIL"):
            print(os.environ["STUB_DETAIL"])
            return
        cards = os.environ.get("STUB_CARDS", "DRE-9001,DRE-9002").split(",")
        print(json.dumps([{"identifier": c, "title": c, "body": "",
                           "labels": [], "blocked_by": []} for c in cards if c]))
    elif cmd == "child-descriptions":
        # The bodies the UI reading is taken from (`plan_artifact.py ui-epic`).
        print(os.environ.get("STUB_DESCRIPTIONS", ""))
    elif cmd == "epics-in-flight":
        # Logged with its flags, so a walk can see WHICH lanes the run asked
        # for: `--sight` reads Planning too (DRE-5278, run by DRE-5280).
        log(" ".join(["epics-in-flight"] + args))
        print(os.environ.get("STUB_EPICS", "[]"))
    else:
        sys.exit("stub linear_ops: unhandled command " + cmd)


if __name__ == "__main__":
    main()
'''

# The read door's reads, as `review_rerun.py dispatch` makes them (DRE-9311).
# The real module reads `linear_ops`' own constants at import, which the stub
# above does not carry; the door is off in these walks (`BUREAU_READ` unset),
# so the door-first read is its Linear copy, and the copy is the stub's `gql`,
# asked by number as `door_reads.linear_cards` asks Linear.
DOOR_READS_STUB = '''#!/usr/bin/env python3
import linear_ops


def linear_cards(ids, **_kw):
    numbers = [int(str(i).split("-")[1]) for i in ids]
    data = linear_ops.gql("query($numbers: [Float!]) { issues }", {"numbers": numbers})
    return list(((data or {}).get("issues") or {}).get("nodes") or [])


def cards(ids, **_kw):
    return linear_cards(ids)
'''

# The epic cap (DRE-5136): the route step asks `epic_cap.py decide` where it
# would answer `activate`. These walks are about the two critics, so the cap
# always has room; tests/test_epic_cap_activation.py walks the queue.
EPIC_CAP_STUB = '''#!/usr/bin/env python3
print("start")
'''

RECONCILE_STUB = '''#!/usr/bin/env python3
import os, sys
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("promote " + " ".join(sys.argv[1:]) + "\\n")
'''

# The hold registry's writer (DRE-6179): every park on these paths holds the
# epic through `hold.py apply`, which writes the `needs-human` label and then
# its stamp. Logged as the label write it makes, so the walks still read the
# label before the lane move, then the reason it was stamped with.
HOLD_STUB = '''#!/usr/bin/env python3
import os, sys
args = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("add-label needs-human\\n")
    f.write("hold " + args[0] + " reason=" + args[args.index("--reason") + 1] + "\\n")
'''

# The routing-verdict stamper (DRE-4593), stubbed for the same reason reconcile
# is: these walks are about the two critics and what they gate, and the stamper
# is exercised by tests/test_planner_stamps_children.py against a fake Linear.
# What the walk has to see is that it RAN, and that it ran before the promotion
# below it — a verdict written after the promoter has already read the card
# would be a verdict that arrived too late.
CHILD_VERDICT_STUB = '''#!/usr/bin/env python3
import os, sys
sys.stdin.read()
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("stamp-verdicts " + " ".join(sys.argv[1:]) + "\\n")
'''

# The proof card's own verdict writer, which the Green Light and activation
# backstops run before the child stamp since DRE-6604. Stubbed as a pass for
# the same reason: tests/test_refiled_proof_card_stamp.py walks those two steps
# against the real check, and these walks only need it to have run.
PROOF_CHECK_STUB = '''#!/usr/bin/env python3
import os, sys
sys.stdin.read()
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("proof-check " + " ".join(sys.argv[1:]) + "\\n")
'''

# `gh`, on PATH, for the ONE vendor call this walk makes: the
# `repos/<owner>/<name>/dispatches` POST `plan_run.fire` shells out to. It
# records the payload verbatim so the walk can read the two keys the ACTIVATE
# route turns on, and honours STUB_GH_RC so a 403'd dispatch is walkable too.
GH_STUB = '''#!/usr/bin/env python3
import os, sys

args = sys.argv[1:]
payload = ""
if "--input" in args:
    with open(args[args.index("--input") + 1]) as f:
        payload = f.read()
rc = int(os.environ.get("STUB_GH_RC", "0"))
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("gh " + " ".join(a for a in args if not a.startswith("/")) + "\\n")
    # Only an rc=0 call is a dispatch that happened. A 403 leaves the attempt
    # in the log and nothing the walk can read as a run on its way.
    f.write(("dispatch " if rc == 0 else "dispatch-failed ") + payload + "\\n")
if rc:
    sys.stderr.write("HTTP 403: Resource not accessible by integration\\n")
sys.exit(rc)
'''


def step(fragment: str) -> dict:
    doc = yaml.safe_load(open(WF).read())
    for job in doc["jobs"].values():
        for s in job.get("steps") or []:
            if fragment.lower() in (s.get("name") or "").lower():
                return s
    raise AssertionError(f"no step named like {fragment!r} in plan.yml")


# The plan route's last moves (DRE-5284).
HANDOFF = "Plan → second critic"
HANDOFF_MINT = "Re-mint bot token — hand-off to the second critic"
PRE_PARK = "First critic — the bound parks in Triage"
# The review route's outcomes the send-back and death walks drive (DRE-5280);
# since DRE-5281 they are the only ones — the activate route runs no review.
REVIEW_RE_REVIEW = "Review — the revised plan is reviewed again"
REVIEW_BOUND = "Review — the bound parks the plan in Triage"
REVIEW_DIED = "Review — the review died"
# The fresh token each bound exit dispatches the planner's rewrite with
# (DRE-7177), minted directly before its step and gated exactly as it is, so
# a walk that reaches the step reaches its mint first.
PRE_PARK_MINT = "Re-mint bot token — the first critic's bound"
REVIEW_BOUND_MINT = "Re-mint bot token — the second critic's bound"
REVIEW_HELD_PASS_MINT = "Re-mint bot token — the held plan's bound"
REVIEW_RECHECK_MINT = "Re-mint bot token — re-check (review mode)"
# The second critic's own steps — the reading, the decision, the re-plan and
# the mints between them. They ran in both modes until DRE-5281 narrowed them
# to review; the outcome walks below ask which OUTCOMES a decision reaches, so
# they leave these out exactly as they did while the steps carried the
# activate clause.
SECOND_CRITIC_STEPS = (
    "Re-mint the model-home read token — postmodel",
    "Select model — second critic",
    "Second critic — cross-epic sight",
    "Second critic — context",
    "Second critic — turn ceiling",
    "Second critic — the previous round",
    "Re-mint bot token — second critic",
    "Second critic — review (before Green Light)",
    "Second critic — turns receipt",
    "Second critic — verdict or death?",
    "Re-mint bot token — after the second critic",
    "Second critic — decision",
    "Turn ceiling — second critic's re-plan",
    "Re-plan after the second critic sent it back",
    "Re-mint the model-home read token — postreplan_cap",
    "Re-plan after the second critic sent it back — out of capacity?",
    "Re-mint bot token — Re-plan after the second critic sent it back on the next rung",
    "Re-plan after the second critic sent it back — on the next rung",
    "Re-plan after the second critic sent it back — finished?",
    "Mechanical findings — the revised plan (review)",
    "Re-mint bot token — send-back",
)
# Round 2 never ran: its outputs are empty, which is how Actions reads them.
NOT_RUN_PRE2 = {"steps.pre2.outputs.action": "", "steps.pre2.outputs.bound": "",
                "steps.pre2.outputs.result": ""}


class CriticWalk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pipeline = os.path.join(self.tmp, ".bureau-pipeline")
        os.makedirs(os.path.join(self.pipeline, "scripts"))
        # plan_footprint.py: the declared-footprint parser plan_critic imports
        # (DRE-3040) — the walk runs the real module, so it needs the real
        # dependency beside it.
        # checkbox_marks.py: the one table of criterion marks both of those
        # read (DRE-3147) — same reason, one module further down.
        # review_rerun.py / plan_run.py: the retry contract the dead-review
        # step now runs (DRE-3286, wired by DRE-3289) and the dispatcher it
        # fires through — real modules, because what this walk is checking is
        # the two payload keys they send.
        # sanitize_untrusted.py: the heredoc writer a multi-finding round's
        # list goes out through (DRE-3251) — imported late, so only walk 12
        # reaches it, and it reaches the REAL one because what that walk
        # checks is the block GitHub would have to parse.
        # plan_seam_gate.py: the seam gate both pre-stage decision steps now run
        # before `decide` (DRE-3398) — the real module, because what these walks
        # check is that a round with no seam decides exactly as it always did.
        # send_back_class.py: the finding classifier the one-off exit asks
        # before it routes a QUESTION (DRE-6359), imported at the top.
        # lane_contract.py and the contract it reads: plan_critic takes its
        # in-flight lanes and its charter's to-build lanes off the start lanes
        # (DRE-7113), imported at the top.
        # untrusted_tags.py: sanitize_untrusted reads the tag switch through
        # it (DRE-9847), imported at the top.
        for name in ("plan_critic.py", "design_parity.py", "plan_footprint.py",
                     "checkbox_marks.py", "execution_result.py",
                     "review_rerun.py", "plan_run.py", "sanitize_untrusted.py",
                     "untrusted_tags.py", "bureau_read.py", "private_finding.py",
                     "plan_seam_gate.py", "console_escalation.py",
                     "send_back_class.py", "lane_contract.py"):
            shutil.copy(os.path.join(SCRIPTS, name),
                        os.path.join(self.pipeline, "scripts", name))
        os.makedirs(os.path.join(self.pipeline, "config"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, "config", "lane-contract.json"),
                    os.path.join(self.pipeline, "config", "lane-contract.json"))
        self._stub("linear_ops.py", LINEAR_STUB)
        self._stub("door_reads.py", DOOR_READS_STUB)
        self._stub("hold.py", HOLD_STUB)
        self._stub("reconcile.py", RECONCILE_STUB)
        self._stub("epic_cap.py", EPIC_CAP_STUB)
        self._stub("plan_child_verdicts.py", CHILD_VERDICT_STUB)
        self._stub("proof_and_demo.py", PROOF_CHECK_STUB)
        self.bin = os.path.join(self.tmp, "bin")
        os.makedirs(self.bin)
        gh = os.path.join(self.bin, "gh")
        with open(gh, "w") as f:
            f.write(GH_STUB)
        os.chmod(gh, 0o755)
        self.thread_path = os.path.join(self.tmp, "thread.json")
        self.log_path = os.path.join(self.tmp, "log.txt")
        self.gho = os.path.join(self.tmp, "step-output")
        # The mechanical step writes this before either decision reads it, and
        # the gate REFUSES an absent one — a seam check that never ran is not
        # the same fact as no seam. Empty is the ordinary case these walks are
        # about: a plan with no seam in it.
        self.structural = os.path.join(self.tmp, "plan-structural.txt")
        for path, seed in ((self.thread_path, "[]"), (self.log_path, ""),
                           (self.gho, ""), (self.structural, "")):
            with open(path, "w") as f:
                f.write(seed)

    def _stub(self, name, body):
        path = os.path.join(self.pipeline, "scripts", name)
        with open(path, "w") as f:
            f.write(body)
        os.chmod(path, 0o755)

    # --- the seams --------------------------------------------------------

    def _shell(self, fragment: str, subs: dict | None = None, expect_rc: int = 0,
               **env_extra):
        """Run a plan.yml step's shell with the run's expressions resolved.

        `expect_rc` for the one branch that is SUPPOSED to leave the step red:
        a re-review dispatch that did not go through hands the run to the medic
        rather than leaving the epic with nothing scheduled (DRE-3291)."""
        script = step(fragment)["run"]
        script = script.replace("${{ runner.temp }}", self.tmp)
        script = script.replace("${{ github.event.client_payload.identifier }}", EPIC)
        script = script.replace("${{ github.repository }}", "dreadnought-foundry/bureau-pipeline")
        for expression, value in (subs or {}).items():
            script = script.replace(expression, value)
        leftover = re.findall(r"\$\{\{[^}]*\}\}", script)
        self.assertEqual(leftover, [], f"unmodelled expressions in {fragment!r}")
        env = dict(
            os.environ,
            PATH=self.bin + os.pathsep + os.environ["PATH"],
            STUB_THREAD=self.thread_path,
            STUB_LOG=self.log_path,
            STUB_EPICS=json.dumps(EPICS_IN_FLIGHT),
            STUB_NOW=STUB_NOW,
            GITHUB_OUTPUT=self.gho,
            GITHUB_STEP_SUMMARY=os.devnull,
            RUNNER_TEMP=self.tmp,
            GITHUB_REPOSITORY="dreadnought-foundry/bureau-pipeline",
            MAX_WIP="8",
            LINEAR_API_KEY="test-key",
        )
        env.update(env_extra)
        out = subprocess.run(["bash", "-e", "-c", script], cwd=self.tmp,
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, expect_rc, out.stdout + out.stderr)
        return out

    def _critic_writes(self, stage: str, result: str, reason: str = "", extra: str = ""):
        """Stand in for the agent step: the critic's own result file."""
        path = os.path.join(self.tmp, f"plan-critic-{stage}.md")
        with open(path, "w") as f:
            f.write(pc.result_line(result, reason) + "\n\n" + extra)
        return path

    def _outputs(self):
        """The step outputs the workflow's `if:` conditions read."""
        out = {}
        for line in open(self.gho).read().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                out[key] = value
        return out

    def _log(self):
        return open(self.log_path).read()

    def _records(self):
        return json.load(open(self.thread_path))

    def _thread(self):
        return [r["body"] for r in self._records()]

    def _note(self):
        """The CEO-facing half of the last round. Each round posts TWO comments
        — this one, then the record alone — so a comment carrying prose can
        never also carry the credential the bound is counted from."""
        return self._thread()[-2]

    def _record(self):
        """The machine half: nothing but the marker line."""
        return self._thread()[-1]

    def _pipeline_comment(self, body: str):
        """A comment the PIPELINE wrote that is not a round record — the
        planner's plan write-up is the real one, posted to the same epic
        through the same `linear_ops.py comment` call and the same key."""
        records = self._records() + [{"body": body, "authored_by_pipeline": True}]
        with open(self.thread_path, "w") as f:
            json.dump(records, f)

    def _stray_comment(self, body: str):
        """A comment somebody who is NOT the pipeline left on the epic. Anyone
        with comment access on the card can post one, and it renders exactly
        like the pipeline's own."""
        records = self._records() + [{"body": body, "authored_by_pipeline": False}]
        with open(self.thread_path, "w") as f:
            json.dump(records, f)

    # --- 1 + 2: sent back, then passing -----------------------------------

    def test_a_plan_is_sent_back_then_passes(self):
        self._critic_writes("pre", pc.SEND_BACK,
                            "DRE-9001 carries no acceptance criteria and DRE-9002 has no repo")
        self._shell("first critic — round 1 decision")
        first = self._outputs()
        self.assertEqual(first["action"], "hold")
        self.assertEqual(first["result"], pc.SEND_BACK)
        self.assertEqual(first["round"], "1")
        # The reason is attached to the epic, not just to the run log.
        self.assertIn("no acceptance criteria", self._log())
        # ...and recorded as a marker the next round reads.
        self.assertEqual(pc.send_backs(self._thread(), pc.STAGE_PRE), 1)

        # Round 2, against a revised plan.
        self._critic_writes("pre", pc.PASS)
        self._shell("first critic — round 2 decision")
        second = self._outputs()
        self.assertEqual(second["action"], "proceed")
        self.assertEqual(second["result"], pc.PASS)
        self.assertEqual(second["round"], "2")

        # And the plan is handed to the second critic — never to Green Light
        # (DRE-5284): the review is asked for from Planning, and the note says
        # where the plan is.
        self._shell(HANDOFF, GH_TOKEN="t", PRE_RESULT=second["result"])
        self.assertEqual([(p["client_payload"]["reason"],
                           p["client_payload"]["trigger_state"])
                          for p in self._dispatches()],
                         [(rr.REASON_REVIEW, rr.TRIGGER_STATE_REVIEW)])
        self.assertNotIn("state ", self._log())
        self.assertNotIn("add-label", self._log())
        note = self._thread()[-1]
        self.assertIn("with the second critic", note)
        self.assertIn("passed", note)

    # --- 3: the seam a round cannot pass over (DRE-3398) -------------------

    def test_a_pass_over_a_seam_is_a_send_back_at_the_first_critic(self):
        """The whole chain through the real step shell: the structural file the
        mechanical step leaves behind, the gate that rewrites the result file,
        and `decide` — unedited — turning the critic's PASS into the round's
        send-back with the seam as its reason.

        The sentence is DRE-3395's reading of DRE-3395's fixture and never a
        literal here, so the two cards cannot silently disagree about it.
        """
        with open(SEAM_FIXTURE) as f:
            lines = plan_seam.seam_findings(json.load(f))
        self.assertEqual(len(lines), 1, "the fixture stopped yielding one seam")
        with open(self.structural, "w") as f:
            f.write(lines[0] + "\n")

        self._critic_writes("pre", pc.PASS)
        self._shell("first critic — round 1 decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold",
                         "a two-epic plan passed the round the critic passed")
        self.assertEqual(out["result"], pc.SEND_BACK)
        self.assertIn(lines[0], out["reason"])
        # The CEO reads it, and the bound counts it — the record is whatever
        # `decide` writes for any send-back.
        self.assertIn("🛑", self._note())
        self.assertIn(lines[0], self._note())
        self.assertIn(lines[0], self._record())
        self.assertEqual(pc.send_backs(self._thread(), pc.STAGE_PRE), 1)

    # --- 4: the bound, at the first critic --------------------------------

    def test_two_failed_rounds_park_in_triage(self):
        self._critic_writes("pre", pc.SEND_BACK, "the epic's cards do not sum to the epic")
        self._shell("first critic — round 1 decision")
        self.assertEqual(self._outputs()["action"], "hold")

        self._critic_writes("pre", pc.SEND_BACK, "the epic's cards still do not sum to the epic")
        self._shell("first critic — round 2 decision")
        out = self._outputs()
        # Since DRE-5276 the first critic's bound parks rather than proceeding,
        # and since DRE-5284 the plan route acts on it: one step, the park.
        self.assertEqual((out["action"], out["bound"]), ("hold", "true"),
                         "a plan circled past the bound instead of parking")
        self.assertIn("still do not sum", self._note(),
                      "the stated reason was not attached")
        self.assertIn("two failed rounds", self._note().lower())
        self.assertIn("still do not sum", self._record())

        decided = {"steps.pre1.outputs.action": "hold",
                   "steps.pre1.outputs.bound": "false",
                   **{f"steps.pre2.outputs.{k}": v for k, v in out.items()}}
        self.assertEqual(
            self._reached_on_the_plan_route(decided, after="First critic — round 2 decision"),
            [PRE_PARK_MINT, PRE_PARK])
        self._shell(PRE_PARK, NOTE=out["note"], FINDING=out["reason"])
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        self.assertNotIn("state Green Light", self._log())
        self.assertEqual(self._dispatches(), [])
        park = self._thread()[-1]
        self.assertIn("🛑", park)
        self.assertIn(pc.BOUND_PARK_LANE, park)
        self.assertIn(out["note"][:60], park)
        self.assertTrue(park.rstrip().endswith(pc.REAPPROVE_HOW + "."), park[-200:])

    def test_a_bound_at_round_one_goes_straight_to_the_park(self):
        """A resumed attempt that already carries one send-back: `decide`
        answers the bound at THIS run's round 1, because the round count is
        read off the epic's records. Nothing buys a third round — no turn
        ceiling, no re-mint, no re-plan, no round 2 — and the park is the one
        plan-route outcome reached."""
        self._pipeline_comment(pc.cycle_marker(EPIC))
        self._pipeline_comment(pc.marker(pc.STAGE_PRE, 1, pc.SEND_BACK,
                                         "the cards do not sum to the epic"))
        self._critic_writes("pre", pc.SEND_BACK, "the cards still do not sum to the epic")
        self._shell("first critic — round 1 decision")
        out = self._outputs()
        self.assertEqual((out["action"], out["bound"]), ("hold", "true"))
        decided = {f"steps.pre1.outputs.{k}": v for k, v in out.items()}
        decided.update(NOT_RUN_PRE2)
        self.assertEqual(self._reached_on_the_plan_route(decided), [PRE_PARK_MINT, PRE_PARK])
        self._shell(PRE_PARK, NOTE=out["note"], FINDING=out["reason"])
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        self.assertEqual(self._dispatches(), [])

    def test_a_first_critic_no_result_is_handed_on_and_never_called_a_pass(self):
        self._shell("first critic — round 1 decision")  # no result file at all
        out = self._outputs()
        self.assertEqual((out["action"], out["result"]), ("proceed", pc.NO_RESULT))
        decided = {f"steps.pre1.outputs.{k}": v for k, v in out.items()}
        decided.update(NOT_RUN_PRE2)
        self.assertEqual(self._reached_on_the_plan_route(decided), [HANDOFF_MINT, HANDOFF])
        self._shell(HANDOFF, GH_TOKEN="t", PRE_RESULT=out["result"])
        self.assertEqual(len(self._dispatches()), 1)
        note = self._thread()[-1]
        self.assertIn("with the second critic", note)
        self.assertIn("no result", note.lower())
        self.assertNotIn("passed", note)

    def test_a_hand_off_that_did_not_go_through_is_said_and_leaves_the_run_red(self):
        """DRE-2034: no receipt on an unconfirmed dispatch. The epic stays in
        Planning carrying the first critic's PASS record; the re-review watcher
        (DRE-5278) owns it from there."""
        self._critic_writes("pre", pc.PASS)
        self._shell("first critic — round 1 decision")
        self._shell(HANDOFF, expect_rc=1, GH_TOKEN="t", PRE_RESULT=pc.PASS,
                    STUB_GH_RC="1")
        self.assertEqual(self._dispatches(), [])
        self.assertEqual(self._lane_writes(), [])
        note = self._thread()[-1]
        self.assertIn("🚨", note)
        self.assertIn("could NOT", note)
        self.assertTrue(pc.pre_passed(self._records()),
                        "the first critic's PASS record is what the watcher reads")

    def _reached_on_the_plan_route(self, known: dict, after: str | None = None) -> list[str]:
        """Which plan-route steps that READ the first critic's decision it makes
        known true — the same three-valued walker the review walks use. `after`
        skips the steps up to and including the named one, which already ran."""
        class Gates(Walk):
            def _name(self, text):
                if text in self.known:
                    return self.known[text]
                return super()._name(text)

            def _call(self, name, args):
                if name in ("success", "always"):
                    return True
                if name in ("cancelled", "failure"):
                    return False
                return Walk._call(name, args)
        facts = {"steps.route.outputs.mode": "plan", "steps.kids.outputs.count": "3",
                 **known}
        walk = Gates(facts, set())
        doc = yaml.safe_load(open(WF).read())
        plan = doc["jobs"]["plan"]["steps"]
        if after is not None:
            plan = plan[[s.get("name") for s in plan].index(after) + 1:]
        return [s["name"] for s in plan
                if re.search(r"steps\.pre[12]\.outputs\.", str(s.get("if") or ""))
                and truth(walk.evaluate(str(s["if"]))) is True]

    # --- 3: Approve means go (DRE-5281) -------------------------------------

    def test_the_second_critic_gates_promotion(self):
        """The CEO approved a plan the second critic passed on this attempt:
        the activate route reads that pass through `post-state` and activates,
        exactly as before, with no review in front of it."""
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        self.assertEqual(self._outputs()["action"], "proceed")
        self._activate()
        log = self._log()
        self.assertIn("state In Progress", log)
        self.assertIn("promote --promote-only", log)
        self.assertEqual(self._dispatches(), [], "a passed plan is not reviewed again")
        # DRE-4593: the children's routing verdicts are written on the way
        # through, before anything is promoted. A child reaching the promoter
        # with no verdict is refused and sits — five of DRE-4425's for about 35
        # hours, all seven of DRE-4467's until a person stamped them by hand.
        self.assertIn("stamp-verdicts stamp --epic DRE-2721", log)
        self.assertLess(log.index("stamp-verdicts"), log.index("promote "))
        self.assertLess(log.index("stamp-verdicts"), log.index("state In Progress"))

    # --- DRE-3291's shapes, walked on the review route (DRE-5281) -----------
    #
    # Until DRE-5281 a send-back after approval asked what the re-plan did to
    # the card SET: the same cards re-ran the review, an added or removed card
    # sent the epic back to Green Light. The review route asks nothing of the
    # kind — the CEO has not seen the plan yet, so a revision is never his to
    # decide — and the three shapes below are its walks of the same moves: a
    # send-back re-plans and re-reviews itself, a changed card set changes
    # nothing, and the bound parks in Triage.

    def _hold(self, reason: str) -> dict:
        self._critic_writes("post", pc.SEND_BACK, reason)
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold")
        return out

    def _summary(self, text: str):
        with open(os.path.join(self.tmp, "post-replan-summary.md"), "w") as f:
            f.write(text)

    def _replan(self, cards: str):
        """The re-plan, as the board sees it afterwards: the child set it left
        (comma-separated). Review mode reads no snapshot and asks no card-set
        question, so this is only what the next steps' Linear reads return."""
        self._cards = cards

    def _sent_back(self, out: dict, expect_rc: int = 0, **env_extra):
        """The review-mode outcome a hold reaches, fed the decision's outputs:
        below the bound the revised plan is reviewed again, at the bound it
        parks in Triage."""
        env = dict(GH_TOKEN="t", FINDING=out["reason"], ROUND=out.get("round", ""),
                   NOTE=out.get("note", ""), REPLAN_OUTCOME="success",
                   STUB_CARDS=getattr(self, "_cards", "DRE-9001,DRE-9002"))
        env.update(env_extra)
        name = (REVIEW_BOUND if out.get("bound") == "true" else REVIEW_RE_REVIEW)
        return self._shell(name, expect_rc=expect_rc, **env)

    def test_a_send_back_re_plans_and_re_runs_the_review_itself(self):
        """The whole point of DRE-3291, on the review route: the epic does not
        move and the run asks for the review itself, from Planning."""
        out = self._hold("DRE-9002 migrates a table but no card manufactures "
                         "the operator step")
        self._replan("DRE-9001,DRE-9002")
        self._summary("Rewrote DRE-9002 so it names who runs the migration.")
        self._sent_back(out)

        log = self._log()
        self.assertNotIn("state ", log, "a re-review writes no lane")
        self.assertNotIn("add-label", log)
        self.assertNotIn("promote", log)

        sent = self._dispatches()
        self.assertEqual(len(sent), 1, log)
        payload = sent[0]["client_payload"]
        self.assertEqual(payload["trigger_state"], rr.TRIGGER_STATE_REVIEW)
        self.assertEqual(payload["reason"], rr.REASON_RE_REVIEW)
        self.assertEqual(payload["identifier"], EPIC)

        notice = self._thread()[-1]
        self.assertIn("round 2", notice)
        self.assertNotIn("of 2", notice, "round N of 2 is the contradiction DRE-4115 cites")
        self.assertIn("names who runs the migration", notice)
        self.assertIn("no card manufactures the operator step", notice)
        self.assertNotIn(pc.REAPPROVE_HOW, notice)
        self.assertNotIn(pc.APPROVAL_LANE, notice,
                         "nothing here is the CEO's to move")

    def test_a_re_plan_that_changed_the_card_set_changes_nothing(self):
        """An added card and a removed card are both just the revision. The
        CEO has not seen this plan, so neither is a shape he must read before
        the review runs again — the epic stays in Planning and the review is
        asked for exactly as it is for the same cards."""
        for after, summary in (("DRE-9001,DRE-9002,DRE-9004",
                                "Added DRE-9004, the operator step for the migration."),
                               ("DRE-9001", "Dropped DRE-9002 — DRE-9001 already covers it.")):
            with self.subTest(after=after):
                for path in (self.thread_path, self.log_path, self.gho):
                    with open(path, "w") as f:
                        f.write("[]" if path == self.thread_path else "")
                out = self._hold("no card manufactures the operator step")
                self._replan(after)
                self._summary(summary)
                self._sent_back(out)
                log = self._log()
                self.assertNotIn("state Green Light", log)
                self.assertNotIn("state ", log)
                self.assertEqual(
                    [(p["client_payload"]["reason"], p["client_payload"]["trigger_state"])
                     for p in self._dispatches()],
                    [(rr.REASON_RE_REVIEW, rr.TRIGGER_STATE_REVIEW)])
                self.assertNotIn(pc.APPROVAL_LANE, self._thread()[-1])

    def test_the_card_set_question_is_gone(self):
        """DRE-5281 deletes the snapshot and the diff with the activate-mode
        send-back that read them."""
        for name in ("Children before the re-plan", "Re-plan — did the card set change?",
                     "Second critic sent the plan back"):
            with self.subTest(step=name):
                with self.assertRaises(AssertionError):
                    step(name)

    def test_a_failed_re_review_dispatch_is_said_and_leaves_the_run_red(self):
        """DRE-2034 at this seam. A 403'd dispatch must not leave the epic
        reading as though a run were on its way — and because no lane was
        written, the step goes red so the medic picks the run up rather than
        the epic sitting in Planning with nothing scheduled."""
        out = self._hold("no card manufactures the operator step")
        self._sent_back(out, expect_rc=1, STUB_GH_RC="1")
        self.assertEqual(self._dispatches(), [])
        self.assertIn("could NOT", self._thread()[-1])
        self.assertNotIn("state ", self._log())
        for body in self._thread():
            self.assertNotIn("🔁", body, self._thread())
            self.assertNotIn("being run again", body, self._thread())

    def test_the_bound_parks_in_triage_whatever_the_card_set(self):
        """The bound is read off the decision. Two real send-backs park for an
        operator whatever the re-plan did to the cards, and buy no third
        review."""
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        self._critic_writes("post", pc.SEND_BACK,
                            "still no card manufactures the operator step",
                            extra="still-open: 1\n")
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual(out["bound"], "true")
        self._replan("DRE-9001,DRE-9002")
        self._sent_back(out)
        log = self._log()
        self.assertIn("state Triage", log)
        self.assertNotIn("state Green Light", log)
        self.assertIn("add-label needs-human", log)
        self.assertLess(log.index("add-label needs-human"), log.index("state Triage"))
        self.assertEqual(self._dispatches(), [],
                         "the bound bought a third review")

    # --- DRE-4115: an answered round stops counting against the next --------
    #
    # The defect, live on DRE-3778 and DRE-4198 (2026-09-19): the post-approval
    # bound counted SEND_BACK markers since a `plan-cycle:` boundary that only
    # the PLAN route ever wrote, and never asked whether the re-plan between two
    # rounds had answered the first one. Once a plan had been sent back twice
    # in its life, every later approval parked it on arithmetic alone — "round
    # 6 of 2" — with the park note telling the operator to take the very act
    # that re-parks it.

    def _critic_says(self, reason: str, further: list[str] = (),
                     still_open: str | None = None):
        """A post-stage SEND_BACK carrying every finding of the round and,
        when the critic was shown a previous round, its reading of which of
        THOSE the revision left open — `still-open: none` or the numbers."""
        extra = "\n".join(f"{i}. {f}" for i, f in enumerate(further, 2))
        if still_open is not None:
            extra += f"\n\nstill-open: {still_open}\n"
        self._critic_writes("post", pc.SEND_BACK, reason, extra)
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold")
        return out

    def _re_review(self, out: dict) -> dict:
        """What a hold reaches on the review route: the revision, then the
        review asked for again below the bound, or the Triage park at it.
        Returns the decision outputs."""
        self._summary("Rewrote the cards the critic named.")
        self._sent_back(out)
        return out

    def test_a_revision_that_answered_every_finding_is_not_parked_on_arithmetic(self):
        """THE REGRESSION (DRE-4115 AC4). Round 1 sends the plan back with two
        findings; the re-plan answers both; round 2 finds one NEW gap and says
        so. That is one open finding on a revised plan — round 1 of the
        revision's own life, not "two failed rounds" — so the epic is NOT
        parked: the plan is revised again and the review re-runs itself, and
        no human is asked to approve a plan whose cards they already read."""
        first = self._critic_says("DRE-9002 migrates a table but no card manufactures the operator step",
                                  ["DRE-9001 carries no acceptance criteria"])
        self.assertEqual(first["bound"], "false")
        self._re_review(first)
        self.assertEqual([p["client_payload"]["reason"] for p in self._dispatches()],
                         ["re-review"])

        # Round 2, on the revised plan: a NEW finding, and every finding of
        # round 1 answered.
        second = self._critic_says("DRE-9001 references a config key nothing creates",
                                   still_open="none")
        self.assertEqual(second["bound"], "false",
                         "an answered round was counted against the next one")
        self.assertNotIn("the bound", second["note"].lower())
        self.assertIn("answered", second["note"].lower())
        self.assertNotIn("of 2", self._note(),
                         "round N of 2 is the contradiction the card cites")

        self._re_review(second)
        log = self._log()
        self.assertNotIn("add-label needs-human", log, "parked on arithmetic alone")
        self.assertNotIn("state Green Light", log)
        self.assertEqual([p["client_payload"]["reason"] for p in self._dispatches()],
                         ["re-review", "re-review"],
                         "the revised plan gets its own review")
        # ...and the sweep's gate holds the children exactly as before — a
        # send-back the revision has not yet been reviewed for is not a release.
        state, _ = pc.post_release(self._thread(), EPIC)
        self.assertEqual(state, pc.POST_HELD)

    def test_a_revision_that_left_a_finding_open_parks_and_names_it(self):
        """DRE-4115 AC2, the other half: sent back twice and STILL not fixed
        is the bound, and the park note says WHICH findings remain open rather
        than reporting a count."""
        first = self._critic_says("no card manufactures the operator step",
                                  ["DRE-9001 carries no acceptance criteria"])
        self._re_review(first)
        second = self._critic_says("DRE-9002 still names nobody to run the migration",
                                   still_open="1")
        self.assertEqual(second["bound"], "true")
        self.assertIn("no card manufactures the operator step", second["open"])
        self.assertNotIn("carries no acceptance criteria", second["open"])
        self.assertIn("still open", second["note"].lower())
        self.assertIn("no card manufactures the operator step", second["note"])

        self._re_review(second)
        log = self._log()
        self.assertIn("state Triage", log)
        self.assertNotIn("state Green Light", log)
        self.assertIn("add-label needs-human", log)
        self.assertEqual(len(self._dispatches()), 1, "the bound bought a third review")
        receipt = self._thread()[-1]
        self.assertIn("no card manufactures the operator step", receipt)
        self.assertIn("still open", receipt.lower())
        self.assertIn(pc.REAPPROVE_HOW, receipt)
        # The move the note names buys a real budget, and the note says so —
        # since DRE-5280 the move to Planning, which opens a fresh attempt.
        self.assertIn("fresh attempt", receipt)
        self.assertIn(pc.REVIEW_LANE, receipt)
        self.assertNotIn("Todo", receipt)
        state, detail = pc.post_release(self._thread(), EPIC)
        self.assertEqual(state, pc.POST_HELD)
        self.assertIn("needs-human", detail)
        self.assertIn("no card manufactures the operator step", detail)

    def test_a_plan_that_keeps_growing_new_gaps_still_reaches_a_person(self):
        """The gate is not weakened. A plan revised MAX_ROUNDS times, each
        revision answering everything the critic named, that STILL comes back
        with new findings is not converging — a person reads it rather than
        the pipeline paying for a fourth review. Two answered rounds is the
        budget; the third send-back parks whatever it found."""
        first = self._critic_says("no card manufactures the operator step")
        self._re_review(first)
        second = self._critic_says("DRE-9001 references a config key nothing creates",
                                   still_open="none")
        self.assertEqual(second["bound"], "false")
        self._re_review(second)
        third = self._critic_says("DRE-9002 assumes a route DRE-9001 does not add",
                                  still_open="none")
        self.assertEqual(third["bound"], "true", "a plan can circle forever")
        self.assertIn("new gaps", third["note"].lower())
        self.assertIn("DRE-9002 assumes a route", third["note"])
        self._re_review(third)
        log = self._log()
        self.assertIn("add-label needs-human", log)
        self.assertEqual(len(self._dispatches()), 2)
        state, detail = pc.post_release(self._thread(), EPIC)
        self.assertEqual(state, pc.POST_HELD)
        self.assertIn("needs-human", detail)

    def test_a_human_re_run_at_the_bound_opens_a_fresh_planning_attempt(self):
        """DRE-4115 AC1, the half that is safe: an operator who clears
        needs-human and re-runs the review — the act, or the approval move
        from Green Light — has settled the plan the park asked about, so the
        review that follows judges the settled plan on its own rounds. Every
        reset costs a person's act, so the loop still ends. On today's code
        the ACTIVATE route wrote no boundary, so DRE-3778 came back at round
        5, then 6, after five approvals."""
        first = self._critic_says("no card manufactures the operator step")
        self._re_review(first)
        second = self._critic_says("DRE-9002 still names nobody to run the migration",
                                   still_open="1")
        self.assertEqual(second["bound"], "true")
        self._re_review(second)
        self.assertIn("add-label needs-human", self._log())
        self.assertTrue(pc.post_bound_reached(self._thread(), EPIC))

        # The operator clears needs-human and posts the act; the relay
        # dispatches the ACTIVATE route with `reason: re-run`.
        self._shell("Route — plan or activate",
                    subs={"${{ github.event.client_payload.trigger_state }}": "in progress"},
                    REASON="re-run")
        self.assertEqual(self._outputs()["mode"], "activate")
        self.assertNotIn("state Planning", self._log(), "the cards were not re-planned")
        self.assertEqual(self._record(), pc.cycle_marker(EPIC),
                         "the human re-run opened no fresh attempt")
        self.assertFalse(pc.post_bound_reached(self._thread(), EPIC))

        # DRE-5281: the activate route runs no review. The fresh attempt has
        # no post round, so `post-state` reads POST_NOT_RUN and the epic is
        # handed to the review it is owed — no lane write here; the review run
        # moves it to Planning itself.
        self._clear_log()
        self._activate()
        self.assertEqual(self._lane_writes(), [])
        self.assertNotIn("promote", self._log())
        self.assertEqual(self._dispatches()[-1]["client_payload"]["reason"],
                         rr.REASON_REVIEW)

        # Round 1 of the fresh attempt: a send-back holds for a revision and
        # says round 1, not round 3.
        third = self._critic_says("DRE-9001 references a config key nothing creates")
        self.assertEqual((third["round"], third["bound"]), ("1", "false"))
        self.assertIn("round 1", self._note())

    def test_the_ceo_approving_a_parked_epic_opens_a_fresh_attempt_too(self):
        """The other trigger the relay has: the approval move INTO In Progress,
        which carries no `reason` at all. Same act by a person, same fresh
        attempt."""
        first = self._critic_says("no card manufactures the operator step")
        self._re_review(first)
        second = self._critic_says("DRE-9002 still names nobody to run the migration",
                                   still_open="1")
        self._re_review(second)
        self._shell("Route — plan or activate",
                    subs={"${{ github.event.client_payload.trigger_state }}": "in progress"},
                    REASON="")
        self.assertEqual(self._record(), pc.cycle_marker(EPIC))
        # ...and on the fresh attempt nothing has passed the plan, so Approve
        # does not start the build: the plan gets its review first.
        self._clear_log()
        self._activate()
        self.assertNotIn("state In Progress", self._log())
        self.assertEqual(self._dispatches()[-1]["client_payload"]["reason"],
                         rr.REASON_REVIEW)

    def test_the_pipelines_own_re_review_opens_no_attempt(self):
        """The pipeline asking for its OWN re-review, or retrying a dead
        review, is not a person settling anything — a boundary there would
        let a plan circle forever, and would hide the tombstone the retry
        ceiling is sized from. Round 1's send-back stands, the re-review is
        round 2, and the answered/open reading is what decides it."""
        first = self._critic_says("no card manufactures the operator step")
        self._re_review(first)
        before = self._thread()
        for reason in ("re-review", "review-retry"):
            self._shell("Route — plan or activate",
                        subs={"${{ github.event.client_payload.trigger_state }}": "in progress"},
                        REASON=reason)
            self.assertEqual(self._outputs()["mode"], "activate")
            self.assertEqual(self._thread(), before, f"{reason} wrote a boundary")

    def test_a_first_approval_opens_no_attempt_either(self):
        """An approval with no post round behind it has nothing to reset: the
        plan route's boundary is the attempt, and a second one would cut the
        first critic's rounds out of the rate the console reads."""
        self._shell("Route — plan or activate",
                    subs={"${{ github.event.client_payload.trigger_state }}": "in progress"},
                    REASON="")
        self.assertEqual(self._outputs()["mode"], "activate")
        self.assertEqual(self._thread(), [])

    def test_the_second_critic_is_shown_the_previous_rounds_findings(self):
        """The reading the bound now turns on is the critic's, so the critic
        has to be SHOWN what the previous round found — numbered, so
        `still-open: 1, 3` means something — and told to write the line. A
        first round is shown nothing and asked for nothing."""
        self._shell("second critic — the previous round")
        prior = open(os.path.join(self.tmp, "plan-critic-prior.md")).read()
        self.assertEqual(prior.strip(), "")

        first = self._critic_says("no card manufactures the operator step",
                                  ["DRE-9001 carries no acceptance criteria"])
        self._re_review(first)
        self._shell("second critic — the previous round")
        prior = open(os.path.join(self.tmp, "plan-critic-prior.md")).read()
        self.assertIn("1. no card manufactures the operator step", prior)
        self.assertIn("2. DRE-9001 carries no acceptance criteria", prior)
        self.assertIn("still-open:", prior)
        # ...and it says WHEN that round ran, off the record's own stamp. The
        # other half of the reading: a plan is older than the estate it is read
        # against, and a change that landed since is a note for the planner
        # rather than a strike. Asserted here, on the file the step actually
        # writes, because the block's own unit test is handed the clock
        # directly and cannot see a caller that never supplies one.
        self.assertIn("That round ran at", prior)
        self.assertIn(pc._pt_clock(STUB_NOW), prior)
        # ...and it reaches the charter the critic reads first.
        charter = subprocess.run(
            [sys.executable, os.path.join(SCRIPTS, "plan_critic.py"), "charter", "post",
             "--prior-file", os.path.join(self.tmp, "plan-critic-prior.md")],
            capture_output=True, text=True, check=True).stdout
        self.assertIn("1. no card manufactures the operator step", charter)

    def test_the_dre_3257_walk_reaches_activation_with_no_human_move(self):
        """The shape DRE-3257 actually had, walked end to end on the review
        route (DRE-5281): SEND_BACK → re-plan → the review re-runs itself →
        THAT review dies → the retry with headroom → PASS → Green Light → one
        Approve → activation.

        The CEO's one Approve is the only human move in the walk; Green Light
        is written once, by the step both critics reach, and nothing parks."""
        self._first_critic_said(pc.PASS)
        out = self._hold("DRE-9002 migrates a table but no card manufactures "
                         "the operator step")
        self.assertEqual(out["round"], "1")

        self._summary("Rewrote DRE-9002 to name the operator who runs it.")
        self._sent_back(out)
        self.assertEqual([p["client_payload"]["reason"] for p in self._dispatches()],
                         [rr.REASON_RE_REVIEW])

        # The re-review run sizes itself off the thread, and DIES at 100.
        self._shell("second critic — turn ceiling", STUB_KIDS="15")
        self.assertEqual(self._outputs()["max_turns"], "100")
        self._died_at("100", "111")
        self.assertEqual([p["client_payload"]["reason"] for p in self._dispatches()],
                         [rr.REASON_RE_REVIEW, rr.REASON_REVIEW_RETRY])

        # The retry reads the tombstone and runs with headroom.
        self._shell("second critic — turn ceiling", STUB_KIDS="15")
        self.assertEqual(self._outputs()["max_turns"], "150")

        # ...and passes. Round 2 of 2 — the death was never a round.
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        final = self._outputs()
        self.assertEqual((final["action"], final["round"]), ("proceed", "2"))
        self._shell(self.GREEN_LIGHT_BOTH)

        # The CEO approves; the relay dispatches the activate route.
        self._activate()

        self.assertEqual(self._lane_writes(), ["state Green Light", "state In Progress"])
        self.assertIn("promote --promote-only", self._log())
        self.assertEqual(len(self._dispatches()), 2, "Approve asked for no review")

    # --- DRE-3241: the review itself dies -----------------------------------

    def test_the_review_ceiling_is_sized_from_the_children(self):
        """The review route counts the children fresh and hands the review
        a ceiling sized for them — fifteen cards get 100, a three-card plan
        gets the floor of 60. Both numbers moved up with DRE-2785's web-tool
        grant and the base again with DRE-3498; the shape did not."""
        self._shell("second critic — turn ceiling", STUB_KIDS="15")
        self.assertEqual(self._outputs()["max_turns"], "100")
        self._shell("second critic — turn ceiling", STUB_KIDS="3")
        self.assertEqual(self._outputs()["max_turns"], "60")

    def test_a_dead_review_leaves_a_tombstone_and_the_sweep_holds_on_it(self):
        """2026-09-05 on DRE-3164, walked. Round 1 sends the plan back; the
        revision is reviewed again; round 2 DIES at its ceiling. Before
        DRE-3241 the thread's newest record was round 1's send-back and every
        sweep quoted it. Now the death is on the epic, the sweep reads it as
        "died — not a rejection", nothing promotes, and the round the retry
        buys is the one that counts."""
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        self.assertEqual(pc.send_backs(self._thread(), pc.STAGE_POST), 1)

        # The action's own record of the death, as claude-code-action writes
        # it — the SAME file DRE-2924's QA gate reads.
        exec_path = os.path.join(self.tmp, "claude-execution-output.json")
        with open(exec_path, "w") as f:
            json.dump([
                {"type": "system", "subtype": "init"},
                {"type": "result", "subtype": "error_max_turns", "is_error": True,
                 "num_turns": 41, "total_cost_usd": 1.73, "duration_ms": 368298,
                 "env": {"ANTHROPIC_API_KEY": "never-in-a-comment"}},
            ], f)
        self._shell(REVIEW_DIED, {
            "${{ steps.posta.outputs.execution_file }}": exec_path,
            "${{ steps.postturns.outputs.max_turns }}": "40",
            "${{ github.run_id }}": "34008698027",
            "${{ github.run_attempt }}": "2",
        }, expect_rc=1)

        # Two comments: the note the CEO reads, then the tombstone alone. The
        # retry line DRE-3289 adds lands after both of them, so the pair is
        # still the last two things written before anything acts on the death.
        note, record = self._thread()[-3], self._thread()[-2]
        self.assertIn("did not finish", note)
        self.assertIn("not a rejection", note)
        self.assertNotIn(pc.REAPPROVE_HOW, note,
                         "the review re-runs itself; the CEO is asked nothing")
        self.assertEqual(record, pc.death_marker(
            "post", "34008698027", 2, "posta", "error_max_turns", 41, 40))
        self.assertNotIn("never-in-a-comment", note + record)
        # Nothing moved and nothing promoted: the job is red, the decision and
        # the activation were never reached.
        log = self._log()
        self.assertNotIn("promote", log)
        self.assertNotIn("state ", log)

        # The sweep reads the same thread: died, not round 1's send-back.
        state, detail = pc.post_release(self._thread(), EPIC)
        self.assertEqual(state, pc.POST_DIED)
        self.assertIn("34008698027", detail)
        refusal = pc.promotion_refusal("DRE-9001", EPIC, "2026-09-10T12:04:00.000Z",
                                       self._records())
        self.assertEqual(pc.refusal_tag(refusal), pc.POST_DIED_TAG)
        self.assertNotIn("operator step", refusal)
        # ...and the dead round spent nothing of the bound.
        self.assertEqual(pc.send_backs(self._thread(), pc.STAGE_POST), 1)

        # The retry runs the review again and it passes. It is round 2 — the
        # death was never a round.
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual((out["action"], out["round"]), ("proceed", "2"))
        self.assertEqual(pc.post_release(self._thread(), EPIC)[0], pc.POST_RELEASED)
        self.assertIsNone(pc.promotion_refusal(
            "DRE-9001", EPIC, "2026-09-10T12:04:00.000Z", self._records()))

    def test_a_dead_review_with_no_execution_file_still_leaves_a_tombstone(self):
        """The action moved its output file once already (execution_result.py):
        an unreadable file is unknown turns, not a second failure."""
        self._shell(REVIEW_DIED, {
            "${{ steps.posta.outputs.execution_file }}": "",
            "${{ steps.postturns.outputs.max_turns }}": "90",
            "${{ github.run_id }}": "1",
            "${{ github.run_attempt }}": "1",
        }, expect_rc=1)
        record = self._thread()[-1]
        self.assertIn("turns=?", record)
        self.assertIn("ceiling=90", record)
        self.assertEqual(pc.post_release(self._thread(), EPIC)[0], pc.POST_DIED)

    # --- DRE-3289: the review re-runs itself once, then parks ---------------

    def _died_at(self, ceiling: str, run: str,
                 subtype: str = "error_max_turns", turns: int | None = None,
                 step_name: str = REVIEW_DIED,
                 **env_extra):
        """The dead-review step, walked for a death at `ceiling` in run `run`.

        The execution file is the one claude-code-action writes and the one
        DRE-2924's QA gate reads. What decides retry-or-leave is the subtype
        in it OR the turns it spent against the ceiling (DRE-3501), so `turns`
        is a knob here: it defaults to one PAST the ceiling, which is what a
        run cut off there spends, and a death that is genuinely the medic's is
        one that stopped short of it.

        `expect_rc=1`: the step ends by failing the job itself, because the
        review step above it no longer does (DRE-3501)."""
        exec_path = os.path.join(self.tmp, f"execution-{run}.json")
        with open(exec_path, "w") as f:
            json.dump([
                {"type": "system", "subtype": "init"},
                {"type": "result", "subtype": subtype, "is_error": True,
                 "num_turns": int(ceiling) + 1 if turns is None else turns,
                 "total_cost_usd": 2.10, "duration_ms": 900000},
            ], f)
        return self._shell(step_name, {
            "${{ steps.posta.outputs.execution_file }}": exec_path,
            "${{ steps.postturns.outputs.max_turns }}": ceiling,
            "${{ github.run_id }}": run,
            "${{ github.run_attempt }}": "1",
        }, expect_rc=1, **env_extra)

    def _dispatches(self) -> list[dict]:
        """Every `repository_dispatch` payload GitHub actually accepted."""
        return [json.loads(line[len("dispatch "):])
                for line in self._log().splitlines()
                if line.startswith("dispatch ")]

    def test_a_dead_review_re_runs_itself_once_and_a_second_death_parks(self):
        """The whole of DRE-3289, walked. A fifteen-card plan's review dies at
        100; the run re-dispatches ITSELF at the higher ceiling with no lane
        move, the next run reads 150 off the thread, and when that one dies too
        the epic parks in Triage with needs-human and a note naming both
        runs."""
        self._shell("second critic — turn ceiling", STUB_KIDS="15")
        self.assertEqual(self._outputs()["max_turns"], "100")

        self._died_at("100", "111")

        # ONE dispatch, on the REVIEW route, saying why it was asked for.
        sent = self._dispatches()
        self.assertEqual(len(sent), 1, self._log())
        payload = sent[0]["client_payload"]
        self.assertEqual(payload["trigger_state"], rr.TRIGGER_STATE_REVIEW)
        self.assertEqual(payload["reason"], "review-retry")
        self.assertEqual(payload["identifier"], EPIC)

        # ...and the epic's lane is not written. The epic is already in
        # Planning and stays there; nothing is asked of the CEO.
        log = self._log()
        self.assertNotIn("state ", log)
        self.assertNotIn("add-label", log)
        self.assertNotIn("promote", log)
        self.assertIn("higher", self._thread()[-1])

        # ...and that receipt was written AFTER the dispatch landed, not ahead
        # of it. "The review is being run again" is a claim about something
        # that has already happened (DRE-2034).
        order = [line.split(" ")[0] for line in log.splitlines()
                 if line.startswith("dispatch ") or line.startswith("comment 🔁")]
        self.assertEqual(order, ["dispatch", "comment"], log)

        # The retry run sizes itself from the thread the dead one left.
        self._shell("second critic — turn ceiling", STUB_KIDS="15")
        self.assertEqual(self._outputs()["max_turns"], "150",
                         "the retry ran into the same wall it just died at")

        # And it dies too. Two deaths is the bound: park for an operator.
        self._died_at("150", "222")
        self.assertEqual(len(self._dispatches()), 1,
                         "a second death must not buy a third attempt")
        log = self._log()
        self.assertIn("add-label needs-human", log)
        self.assertIn("state Triage", log)
        self.assertNotIn("state Green Light", log)
        park = self._thread()[-1]
        self.assertIn("111", park)
        self.assertIn("222", park)
        self.assertIn("150", park, "the ceiling the second one still could not finish under")
        # ...ending on the module's way back (DRE-5280), never the act.
        self.assertTrue(park.rstrip().endswith(pc.REAPPROVE_HOW + "."), park[-200:])
        self.assertNotIn(rr.RERUN_REVIEW_ACT, park)

    def test_a_non_turn_death_dispatches_nothing_and_writes_no_lane(self):
        """The medic owns every other death and retries it once already
        (`medic_retry.RULE_TURN_EXHAUSTION` is the only one it refuses). Two
        automatic retries of one run is the DRE-2937 failure, at ~$16 a go."""
        self._died_at("90", "333", subtype="error_during_execution", turns=20)
        self.assertEqual(self._dispatches(), [])
        log = self._log()
        self.assertNotIn("state ", log)
        self.assertNotIn("add-label", log)
        # Still exactly the two comments a death always wrote.
        self.assertEqual(log.count("comment "), 2, log)
        self.assertEqual(pc.post_release(self._thread(), EPIC)[0], pc.POST_DIED)

    # --- DRE-3501: the result file decides, not the step outcome -----------

    def test_a_review_cut_off_after_writing_its_verdict_is_an_ordinary_round(self):
        """agent-bureau run 34144302622, walked. The review FINISHED at turn 51
        of a 48-turn ceiling — `"subtype": "success"` — and the action marked
        its step failed anyway. The rail read the step: tombstone, no decision,
        and a `PLAN-CRITIC: PASS` nobody ever opened. Now the verdict step
        reads the FILE, the tombstone's own gate needs NO_RESULT, and the round
        is ordinary."""
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — verdict or death?")
        self.assertEqual(self._outputs()["verdict"], pc.PASS,
                         "the tombstone's gate is `== NO_RESULT`")
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual((out["action"], out["result"]), ("proceed", pc.PASS))
        self.assertEqual(pc.post_release(self._thread(), EPIC)[0], pc.POST_RELEASED)
        for body in self._thread():
            self.assertNotIn("🪦", body, "no tombstone is composed for a round")

    def test_a_review_that_wrote_nothing_still_reaches_the_tombstone(self):
        """The other side of the same gate, and the whole of what keeps the
        DRE-3241 trap closed: no result file is NO_RESULT, NO_RESULT is the
        tombstone's gate, and the over-ceiling finish is read as the turn cap
        — so the review is asked for again instead of being left to a medic
        that refuses turn caps."""
        self._shell("second critic — verdict or death?")
        self.assertEqual(self._outputs()["verdict"], pc.NO_RESULT)
        self._died_at("48", "34144302622", subtype="success", turns=51)
        note = self._thread()[-3]
        self.assertIn("ran out of turns — 51 of its 48-turn ceiling", note)
        self.assertNotIn("(success)", note)
        self.assertEqual(len(self._dispatches()), 1, self._log())

    def test_a_failed_dispatch_is_said_and_never_claimed_as_started(self):
        """DRE-2034's rule at this seam: a 403'd dispatch must not leave the
        epic reading as though a run were on its way — not as the last comment,
        and not ANYWHERE above it either. A retraction underneath a false claim
        does not unwrite the claim: the thread is the record a person reads
        back, and it would say "it is being run again" forever."""
        self._died_at("90", "444", STUB_GH_RC="1")
        self.assertEqual(self._dispatches(), [])
        self.assertIn("could NOT", self._thread()[-1])
        self.assertNotIn("state ", self._log())
        for body in self._thread():
            self.assertNotIn("🔁", body, self._thread())
            self.assertNotIn("being run again", body, self._thread())

    def test_two_failed_rounds_park_in_triage_with_needs_human(self):
        """DRE-3088: the second critic's bound PARKS. The old rail activated
        the epic here — "two failed rounds and the work proceeds regardless" —
        and built a plan the critic had held twice; since DRE-5280 the park is
        Triage, for an operator, never Green Light."""
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        # ...and held twice ON THE SAME GAP (DRE-4115): round 2 says round 1's
        # finding is still open.
        self._critic_writes("post", pc.SEND_BACK,
                            "still no card manufactures the operator step",
                            extra="still-open: 1\n")
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold")
        self.assertEqual(out["bound"], "true")
        self.assertIn("still no card", self._note())
        self.assertIn("two failed rounds", self._note().lower())
        self._sent_back(out)
        log = self._log()
        self.assertIn("state Triage", log)
        self.assertNotIn("state Green Light", log)
        self.assertIn("add-label needs-human", log)
        self.assertNotIn("promote", log)
        self.assertNotIn("state In Progress", log)
        receipt = self._thread()[-1]
        self.assertIn("Parked in Triage", receipt)
        self.assertIn("no card manufactures the operator step", receipt)
        self.assertNotIn("Todo", receipt)
        # The way back is the module's sentence, rewritten by DRE-5280: the
        # move to Planning, never the re-run act.
        self.assertIn(pc.REAPPROVE_HOW, receipt)
        self.assertIn(pc.REVIEW_LANE, receipt)
        self.assertNotIn(rr.RERUN_REVIEW_ACT, receipt)
        # ...and the sweep's gate reads the same thread the same way.
        state, _ = pc.post_release(self._thread(), EPIC)
        self.assertEqual(state, pc.POST_HELD)

    # --- 7: a re-plan is a fresh attempt ----------------------------------

    def test_a_re_planned_epic_gets_its_own_rounds(self):
        """The bound is per planning ATTEMPT. An epic sent back to Triage is
        re-planned from scratch (the route step: "plan, or RE-plan if children
        exist"), and the new plan must get the one revision round the design
        promises — not be pushed to the CEO on its first send-back because a
        previous, unrelated attempt spent the budget."""
        self._critic_writes("pre", pc.SEND_BACK, "the cards do not sum to the epic")
        self._shell("first critic — round 1 decision")
        self._critic_writes("pre", pc.SEND_BACK, "the cards still do not sum to the epic")
        self._shell("first critic — round 2 decision")
        self.assertEqual(self._outputs()["action"], "hold")
        self.assertEqual(pc.send_backs(self._thread(), pc.STAGE_PRE), 2)

        # The CEO sends it back to Triage; the route step re-plans it. That is
        # where the new attempt's boundary is written.
        self._shell(
            "Route — plan or activate",
            subs={"${{ github.event.client_payload.trigger_state }}": "triage"},
        )
        self.assertIn("state Planning", self._log())

        # Round 1 of the NEW attempt: a send-back holds it for the revision
        # round, and says round 1 rather than counting the old attempt's.
        self._critic_writes("pre", pc.SEND_BACK, "DRE-9005 carries no acceptance criteria")
        self._shell("first critic — round 1 decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold",
                         "a re-planned epic inherited the previous attempt's spent budget")
        self.assertEqual(out["round"], "1")
        self.assertIn("round 1 of 2", self._note())

        # ...and it is still bounded: the second send-back of the NEW attempt
        # parks with the reason attached (DRE-5276).
        self._critic_writes("pre", pc.SEND_BACK, "DRE-9005 still carries none")
        self._shell("first critic — round 2 decision")
        self.assertEqual((self._outputs()["action"], self._outputs()["bound"]),
                         ("hold", "true"))
        self.assertIn("two failed rounds", self._note().lower())

    # --- 7b: only the approval move activates (DRE-3100) --------------------

    def test_a_planning_entry_with_children_is_a_re_plan_not_an_activation(self):
        """DRE-3060, 2026-09-04: the CEO moved an epic with nine children
        through Planning to say "plan this again"; the route read "not Triage,
        and children exist" as approval, the post-approval critic held the plan
        twice more, and the rail activated it anyway. A Planning entry is a
        planner's verb whatever the child count."""
        self._shell(
            "Route — plan or activate",
            subs={"${{ github.event.client_payload.trigger_state }}": "planning"},
            STUB_KIDS="9",
        )
        out = self._outputs()
        self.assertEqual(out["mode"], "plan")
        self.assertEqual(out["kids"], "9")
        log = self._log()
        self.assertIn("state Planning", log, "a re-plan opens a fresh planning attempt")
        self.assertNotIn("state In Progress", log)
        self.assertNotIn("promote", log)
        # DRE-5280: a Planning entry the pipeline asked for to have the plan
        # REVIEWED is the review route, not a re-plan — for every reason a
        # review is asked with.
        for reason in self.REVIEW_REASONS:
            self.assertEqual(self._route("planning", reason, kids="9"), "review", reason)

    def test_a_todo_entry_with_children_does_not_activate_either(self):
        """An epic in Todo dispatches nothing at the relay (DRE-2725); if one
        ever reached this step it must still not be read as approved."""
        self._shell(
            "Route — plan or activate",
            subs={"${{ github.event.client_payload.trigger_state }}": "todo"},
            STUB_KIDS="3",
        )
        self.assertEqual(self._outputs()["mode"], "plan")
        for reason in self.REVIEW_REASONS:
            self.assertEqual(self._route("todo", reason, kids="3"), "review", reason)

    def test_only_the_in_progress_entry_activates(self):
        self._shell(
            "Route — plan or activate",
            subs={"${{ github.event.client_payload.trigger_state }}": "in progress"},
            STUB_KIDS="9",
        )
        self.assertEqual(self._outputs()["mode"], "activate")
        self.assertNotIn("state Planning", self._log())
        # The pipeline's own re-asks on an approved epic, the re-review
        # watcher's In Progress re-ask (DRE-5278) and a person's act still
        # arrive at the activate route; since DRE-5281 that route runs no
        # review, so each of them reaches `Activate the approved epic`, which
        # hands a plan the second critic has not passed to the review. Only
        # `review` — that hand-back — is the review route from In Progress.
        for reason in ("", rr.REASON_RERUN_ACT, rr.REASON_RE_REVIEW,
                       rr.REASON_REVIEW_RETRY):
            self.assertEqual(self._route("in progress", reason, kids="9"),
                             "activate", reason)
            self.assertNotIn("state Planning", self._log(), reason)
        self.assertEqual(self._route("in progress", rr.REASON_REVIEW, kids="9"),
                         "review")

    # --- DRE-5281: Approve means go -----------------------------------------
    #
    # The activate route runs no review. `Activate the approved epic` reads
    # `plan_critic.py post-state` off the epic's thread: on POST_RELEASED (the
    # newest post round on this attempt is a PASS, and only that) it activates
    # exactly as before; on anything else it writes no lane, asks for the
    # review it missed (`--reason review --trigger-state "in progress"`), and
    # says so after the dispatch went through. The review run that dispatch
    # starts moves the epic to Planning itself.
    #
    # LIVE SAFETY. Epics approved under the old rule are In Progress the day
    # this lands, some with a held send-back, some with a review queued behind
    # the planner slot, some with a review that already passed. Each shape is
    # walked here as the thread it actually carries.

    def _activate(self, expect_rc: int = 0, **env_extra):
        env = dict(GH_TOKEN="t")
        env.update(env_extra)
        return self._shell("Activate the approved epic", expect_rc=expect_rc, **env)

    def _old_rule_attempt(self, *post_records: str):
        """An epic planned and approved under the old rule: the attempt's
        boundary, the first critic's PASS, the old Green Light note, then
        whatever the old post-approval route wrote — each as the pipeline
        posts it."""
        self._pipeline_comment(pc.cycle_marker(EPIC))
        self._pipeline_comment(pc.marker(pc.STAGE_PRE, 1, pc.PASS))
        self._pipeline_comment("✅ Ready for you in Green Light.")
        for body in post_records:
            self._pipeline_comment(body)

    def _handed_back(self) -> dict:
        """The walk's one hand-back: exactly one dispatch, on the activate
        lane with the review reason, no lane written, nothing promoted, and
        the note posted AFTER the dispatch landed. Returns the payload."""
        sent = self._dispatches()
        self.assertEqual(len(sent), 1, self._log())
        payload = sent[0]["client_payload"]
        self.assertEqual((payload["reason"], payload["trigger_state"]),
                         (rr.REASON_REVIEW, rr.TRIGGER_STATE_ACTIVATE))
        self.assertEqual(payload["identifier"], EPIC)
        self.assertEqual(self._lane_writes(), [], "the hand-back writes no lane")
        log = self._log()
        self.assertNotIn("promote", log)
        self.assertNotIn("stamp-verdicts", log)
        note = self._thread()[-1]
        self.assertIn("approved before both critics read it", note)
        self.assertIn("review it missed", note)
        self.assertIn("Green Light passed", note)
        self.assertNotIn(rr.RERUN_REVIEW_ACT, note, "the pipeline asked; nobody has to")
        order = [line.split(" ")[0] for line in log.splitlines()
                 if line.startswith("dispatch ") or line.startswith("comment ↩️")]
        self.assertEqual(order, ["dispatch", "comment"],
                         "the receipt is written from the dispatch, never ahead of it")
        # ...and the run that dispatch starts is the review route, which moves
        # the epic to Planning itself.
        self.assertEqual(self._route(payload["trigger_state"], payload["reason"]), "review")
        self.assertIn("state Planning", self._log())
        return payload

    def test_a_passed_old_rule_epic_just_promotes(self):
        """DRE-5129's shape: approved under the old rule, and its attempt's
        newest post round PASSED. Released — the children promote, nothing is
        dispatched, and nothing asks the CEO for anything."""
        self._old_rule_attempt(
            pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "a gap the re-plan answered"),
            pc.marker(pc.STAGE_POST, 2, pc.PASS))
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_RELEASED)
        self._activate()
        self.assertEqual(self._lane_writes(), ["state In Progress"])
        self.assertEqual(self._dispatches(), [])
        log = self._log()
        self.assertIn("promote --promote-only", log)
        self.assertLess(log.index("stamp-verdicts"), log.index("state In Progress"))
        self.assertLess(log.index("state In Progress"), log.index("promote "))
        self.assertIn("▶️ Epic activated", self._thread()[-1])

    def test_a_pass_recorded_before_the_approval_activates(self):
        """The new rule's own shape: the second critic passed the plan in
        Planning, the epic went to Green Light, and THEN the CEO approved it.
        The PASS sits above the approval in the thread, which is the point."""
        self._first_critic_said(pc.PASS)
        self._pipeline_comment(pc.marker(pc.STAGE_POST, 1, pc.PASS))
        self._pipeline_comment("✅ Ready for you in Green Light. Both critics passed "
                               "this plan. Approve starts the build.")
        self._activate()
        self.assertEqual(self._lane_writes(), ["state In Progress"])
        self.assertEqual(self._dispatches(), [])
        self.assertIn("promote --promote-only", self._log())

    def test_an_old_rule_epic_with_a_held_send_back_takes_the_hand_back(self):
        """DRE-5240's shape: approved under the old rule, sent back at round 1
        by the old post-approval critic, the old re-plan and 🔁 re-review
        cycle running. The re-review watcher's In Progress re-ask (or a
        person's act) reaches the activate route, which reads POST_HELD and
        hands the epic to the review — never back to Green Light."""
        self._old_rule_attempt(
            pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "no card manufactures the operator step"),
            "🔁 The review is being run again by the pipeline, on its own, as round 2.")
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_HELD)
        self.assertEqual(self._route("in progress", rr.REASON_RE_REVIEW), "activate")
        self.assertTrue(self._thread()[-1].startswith("🔁"),
                        "the pipeline's re-ask opened no attempt")
        self._clear_log()
        self._activate()
        self._handed_back()
        # The review it gets is round 2 of the SAME attempt: the old round-1
        # send-back is still the round the bound counts from.
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_HELD)

    def test_an_old_rule_epic_with_a_queued_review_takes_the_hand_back(self):
        """DRE-4626's shape, with the re-review held behind the planners'
        Linear allowance (DRE-8616): the held receipt is a planner-hold record,
        not a critic round, so the epic still reads POST_HELD and the run that
        finally starts takes the hand-back like any other."""
        import planner_allowance
        at = datetime(2026, 9, 30, 17, 22, tzinfo=UTC)
        held = planner_allowance.format_receipt(
            "held", card=EPIC, run="34500000001", repo="dreadnought-foundry/bureau-pipeline",
            remaining=40, limit=5000, at=at, next_read=at + timedelta(minutes=5),
            every=5, until=at + timedelta(minutes=60))
        self._old_rule_attempt(
            pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "DRE-9002 names no operator"),
            "🔁 The review is being run again by the pipeline, on its own, as round 2.",
            held)
        self.assertIsNotNone(planner_allowance.parse_receipt(held))
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_HELD)
        self._activate()
        self._handed_back()

    def test_an_old_rule_epic_at_the_bound_takes_the_hand_back(self):
        self._old_rule_attempt(
            pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "first gap"),
            pc.marker(pc.STAGE_POST, 2, pc.SEND_BACK, "second gap"))
        self.assertTrue(pc.post_bound_reached(self._records(), EPIC))
        self._activate()
        self._handed_back()

    def test_a_newest_no_result_takes_the_hand_back_not_the_activation(self):
        """A crash is not a rejection and not a pass either: the children wait
        for a round that decided."""
        self._old_rule_attempt(pc.marker(pc.STAGE_POST, 1, pc.NO_RESULT))
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_NOT_RUN)
        self._activate()
        self._handed_back()

    def test_a_dead_review_takes_the_hand_back(self):
        self._old_rule_attempt(pc.death_marker(pc.STAGE_POST, "111", 1, "posta",
                                               "error_max_turns", 101, 100))
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_DIED)
        self._activate()
        self._handed_back()

    def test_an_epic_no_review_ever_read_takes_the_hand_back(self):
        """Shape (iii): approved with no post round on its attempt at all."""
        self._old_rule_attempt()
        self.assertEqual(pc.post_release(self._records(), EPIC)[0], pc.POST_NOT_RUN)
        self._activate()
        self._handed_back()

    def test_a_hand_back_that_did_not_go_through_is_said_and_leaves_the_run_red(self):
        """DRE-2034: no receipt on an unconfirmed dispatch, no lane written,
        and a red step so the medic picks the run up — the promoter holds the
        children meanwhile under a refusal that names the way back."""
        self._old_rule_attempt(pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "a gap"))
        self._activate(expect_rc=1, STUB_GH_RC="1")
        self.assertEqual(self._dispatches(), [])
        self.assertEqual(self._lane_writes(), [])
        self.assertNotIn("promote", self._log())
        note = self._thread()[-1]
        self.assertIn("🚨", note)
        self.assertIn("could NOT", note)
        for body in self._thread():
            self.assertNotIn("↩️", body)

    def _clear_log(self):
        for path in (self.log_path, self.gho):
            with open(path, "w") as f:
                f.write("")

    # --- DRE-5280: the review route ----------------------------------------

    #: Every reason a review is asked with — review_rerun's words, never
    #: restated: the plan route's hand-off, the pipeline's two re-asks and a
    #: person's act.
    REVIEW_REASONS = (rr.REASON_REVIEW, rr.REASON_RE_REVIEW,
                      rr.REASON_REVIEW_RETRY, rr.REASON_RERUN_ACT)

    def _route(self, lane: str, reason: str, kids: str = "4") -> str:
        """The route step's answer for one row of the card's table, from a clean
        log and output file, so a row is read on its own."""
        for path in (self.log_path, self.gho):
            with open(path, "w") as f:
                f.write("")
        self._shell("Route — plan or activate",
                    subs={"${{ github.event.client_payload.trigger_state }}": lane},
                    REASON=reason, STUB_KIDS=kids)
        return self._outputs()["mode"]

    def test_the_route_table(self):
        """The card's table, row by row: `review` for every review reason from
        any lane but In Progress, and for the activate route's hand-back
        (`in progress` + `review`); `activate` and `plan` for the unchanged
        rows. A review run writes Planning itself."""
        rows = [("in progress", reason, "activate")
                for reason in ("", rr.REASON_RERUN_ACT, rr.REASON_RE_REVIEW,
                               rr.REASON_REVIEW_RETRY)]
        rows.append(("in progress", rr.REASON_REVIEW, "review"))
        for lane in ("planning", "triage", "green light", "todo", "backlog"):
            rows.append((lane, "", "plan"))
            rows += [(lane, reason, "review") for reason in self.REVIEW_REASONS]
        for lane, reason, mode in rows:
            with self.subTest(lane=lane, reason=reason):
                self.assertEqual(self._route(lane, reason), mode)
                log = self._log()
                if mode == "activate":
                    self.assertNotIn("state ", log)
                else:
                    self.assertEqual(log.count("state "), 1, log)
                    self.assertIn("state Planning", log)

    def test_a_review_opens_an_attempt_only_for_a_persons_re_run_at_a_park(self):
        """`activate-cycle` decides, as on the activate route: the pipeline's
        own reasons never refund a budget, and a person's re-run at the bound
        opens a fresh attempt."""
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        before = self._thread()
        for reason in (rr.REASON_REVIEW, rr.REASON_RE_REVIEW, rr.REASON_REVIEW_RETRY,
                       rr.REASON_RERUN_ACT):
            self.assertEqual(self._route("planning", reason), "review")
            self.assertEqual(self._thread(), before, f"{reason} opened an attempt below the bound")
        self._critic_writes("post", pc.SEND_BACK,
                            "still no card manufactures the operator step",
                            extra="still-open: 1\n")
        self._shell("second critic — decision")
        self.assertEqual(self._outputs()["bound"], "true")
        for reason in (rr.REASON_REVIEW, rr.REASON_RE_REVIEW, rr.REASON_REVIEW_RETRY):
            at_bound = self._thread()
            self.assertEqual(self._route("triage", reason), "review")
            self.assertEqual(self._thread(), at_bound, f"{reason} refunded the budget")
        self.assertEqual(self._route("triage", rr.REASON_RERUN_ACT), "review")
        self.assertEqual(self._record(), pc.cycle_marker(EPIC))

    def _reached(self, known: dict) -> list[str]:
        """Which REVIEW-MODE outcome steps a decision reaches: every step gated
        on review mode that is not one of the second critic's own steps, whose
        `if:` the decision's own outputs make KNOWN true — read by the same
        three-valued walker the planner wiring tests use. A step the plan
        route runs too (the split-ledger derive, DRE-6055) is shared plumbing,
        not an outcome, and is skipped like an activate-route step."""
        class Gates(Walk):
            def _name(self, text):
                # A step's outcome is a fact the walk is handed, like its outputs.
                if text in self.known:
                    return self.known[text]
                return super()._name(text)
        walk = Gates(dict(known, **{"steps.route.outputs.mode": "review"}), set())
        doc = yaml.safe_load(open(WF).read())
        out = []
        for s in doc["jobs"]["plan"]["steps"]:
            gate = str(s.get("if") or "")
            if (self.REVIEW_MODE not in gate) or (self.ACTIVATE_MODE in gate) \
                    or (self.PLAN_MODE in gate):
                continue
            if s.get("name") in SECOND_CRITIC_STEPS:
                continue
            if truth(walk.evaluate(gate)) is True:
                out.append(s["name"])
        return out

    REVIEW_MODE = "steps.route.outputs.mode == 'review'"
    ACTIVATE_MODE = "steps.route.outputs.mode == 'activate'"
    PLAN_MODE = "steps.route.outputs.mode == 'plan'"
    GREEN_LIGHT_BOTH = "Epic → Green Light — both critics passed"

    def _decided(self) -> dict:
        """The decision step's outputs, keyed the way the gates read them."""
        return {f"steps.post1.outputs.{k}": v for k, v in self._outputs().items()}

    def _first_critic_said(self, result: str, reason: str = ""):
        """The plan route's records: the attempt's boundary and the first
        critic's round, both as the pipeline posts them."""
        self._pipeline_comment(pc.cycle_marker(EPIC))
        self._pipeline_comment(pc.marker(pc.STAGE_PRE, 1, result, reason))

    def _lane_writes(self) -> list[str]:
        return [line for line in self._log().splitlines()
                if line.startswith(("state ", "add-label "))]

    def test_review_pass_with_the_first_critics_pass_reaches_green_light(self):
        self._first_critic_said(pc.PASS)
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        decided = self._decided()
        self.assertEqual(decided["steps.post1.outputs.pre_passed"], "true")
        self.assertEqual(self._reached(decided), [self.GREEN_LIGHT_BOTH])
        self._shell(self.GREEN_LIGHT_BOTH)
        self.assertEqual(self._lane_writes(), ["state Green Light"])
        log = self._log()
        self.assertLess(log.index("stamp-verdicts"), log.index("state Green Light"),
                        "the verdicts are stamped before the epic reaches the CEO")
        note = self._thread()[-1]
        self.assertIn("both critics passed", note.lower())
        self.assertIn(pc.PASS, note)
        self.assertIn("Approve", note)

    def test_review_pass_after_a_first_critic_no_result_never_calls_it_a_pass(self):
        self._first_critic_said(pc.NO_RESULT)
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        decided = self._decided()
        self.assertEqual(self._reached(decided), [self.GREEN_LIGHT_BOTH])
        self._shell(self.GREEN_LIGHT_BOTH)
        self.assertEqual(self._lane_writes(), ["state Green Light"])
        note = self._thread()[-1]
        self.assertIn(pc.NO_RESULT, note)
        self.assertIn("no result", note.lower())
        self.assertNotIn("both critics passed", note.lower())

    def test_review_pass_on_a_plan_the_first_critic_held_parks_in_triage(self):
        self._first_critic_said(pc.SEND_BACK, "the cards do not sum to the epic")
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        decided = self._decided()
        self.assertEqual(decided["steps.post1.outputs.pre_passed"], "false")
        self.assertEqual(self._reached(decided),
                         [REVIEW_HELD_PASS_MINT,
                          "Review — the second critic passed a plan the first critic held"])
        self._shell("Review — the second critic passed a plan the first critic held")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        note = self._thread()[-1]
        self.assertIn("first critic", note)
        self.assertTrue(note.rstrip().endswith(pc.REAPPROVE_HOW + "."), note[-200:])

    def test_review_no_result_asks_once_then_parks_at_the_bound(self):
        name = "Review — the second critic produced no result"
        self._first_critic_said(pc.PASS)
        self._shell("second critic — decision")  # no result file at all
        decided = self._decided()
        self.assertEqual(decided["steps.post1.outputs.result"], pc.NO_RESULT)
        self.assertEqual(decided["steps.post1.outputs.no_results"], "1")
        self.assertEqual(self._reached(decided), [name])
        self._shell(name, NO_RESULTS="1", GH_TOKEN="t")
        sent = self._dispatches()
        self.assertEqual([(p["client_payload"]["reason"], p["client_payload"]["trigger_state"])
                          for p in sent],
                         [(rr.REASON_REVIEW, rr.TRIGGER_STATE_REVIEW)])
        self.assertEqual(self._lane_writes(), [])
        self.assertIn("⚠️", self._thread()[-1])
        order = [line.split(" ")[0] for line in self._log().splitlines()
                 if line.startswith("dispatch ") or line.startswith("comment ⚠️")]
        self.assertEqual(order[-2:], ["dispatch", "comment"],
                         "the receipt is written from the dispatch, never ahead of it")

        # The re-asked review produces no result again: the attempt's
        # MAX_ROUNDS-th, and the epic parks for an operator.
        self._shell("second critic — decision")
        decided = self._decided()
        self.assertEqual(decided["steps.post1.outputs.no_results"], str(pc.MAX_ROUNDS))
        self.assertEqual(self._reached(decided), [name])
        self._shell(name, NO_RESULTS=str(pc.MAX_ROUNDS), GH_TOKEN="t")
        self.assertEqual(len(self._dispatches()), 1, "no second re-ask")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        self.assertTrue(self._thread()[-1].rstrip().endswith(pc.REAPPROVE_HOW + "."))

    def test_review_send_back_re_plans_and_dispatches_a_re_review(self):
        name = "Review — the revised plan is reviewed again"
        self._first_critic_said(pc.PASS)
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        decided = self._decided()
        self.assertEqual((decided["steps.post1.outputs.action"],
                          decided["steps.post1.outputs.bound"]), ("hold", "false"))
        # DRE-5299: the revision is read, re-checked and uploaded on this path,
        # and the re-review is reached only once the re-check passed it.
        self.assertEqual(self._reached(decided),
                         ["Plan artifact — published source", REVIEW_RECHECK_MINT,
                          "Re-check the revised plan — review mode"])
        self.assertEqual(
            self._reached(dict(decided, **{"steps.recheck_review.outputs.ok": "false"})),
            ["Plan artifact — published source", REVIEW_RECHECK_MINT,
             "Re-check the revised plan — review mode"])
        self.assertEqual(
            self._reached(dict(decided, **{"steps.recheck_review.outputs.ok": "true"})),
            ["Plan artifact — published source", REVIEW_RECHECK_MINT,
             "Re-check the revised plan — review mode",
             "Plan artifact — upload source (review)", name])
        # Nothing here is the CEO's to decide, so no card-set question is
        # asked — and since DRE-5281 no step asks it at all.
        with self.assertRaises(AssertionError):
            step("Re-plan — did the card set change?")
        self._summary("Rewrote DRE-9002 to name the operator who runs it.")
        self._shell(name, GH_TOKEN="t", FINDING=decided["steps.post1.outputs.reason"],
                    ROUND=decided["steps.post1.outputs.round"], REPLAN_OUTCOME="success")
        sent = self._dispatches()
        self.assertEqual([(p["client_payload"]["reason"], p["client_payload"]["trigger_state"])
                          for p in sent],
                         [(rr.REASON_RE_REVIEW, rr.TRIGGER_STATE_REVIEW)])
        self.assertEqual(self._lane_writes(), [])
        receipt = self._thread()[-1]
        self.assertIn("🔁", receipt)
        self.assertIn("round 2", receipt)
        self.assertIn("operator step", receipt)

    def test_review_bound_parks_in_triage(self):
        name = "Review — the bound parks the plan in Triage"
        self._first_critic_said(pc.PASS)
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        self._critic_writes("post", pc.SEND_BACK,
                            "still no card manufactures the operator step",
                            extra="still-open: 1\n")
        self._shell("second critic — decision")
        decided = self._decided()
        self.assertEqual(decided["steps.post1.outputs.bound"], "true")
        self.assertEqual(self._reached(decided), [REVIEW_BOUND_MINT, name])
        self._shell(name, NOTE=decided["steps.post1.outputs.note"],
                    FINDING=decided["steps.post1.outputs.reason"],
                    REPLAN_OUTCOME="success")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        self.assertEqual(self._dispatches(), [])
        note = self._thread()[-1]
        self.assertIn("🛑", note)
        self.assertIn(decided["steps.post1.outputs.note"][:60], note)
        self.assertIn(pc.BOUND_PARK_LANE, note)
        self.assertTrue(note.rstrip().endswith(pc.REAPPROVE_HOW + "."), note[-200:])

    def test_review_death_retries_once_and_the_second_parks_in_triage(self):
        name = "Review — the review died"
        died = {"steps.posta.outcome": "failure",
                "steps.postverdict.outputs.verdict": pc.NO_RESULT}
        self.assertEqual(self._reached(died), [name])
        self._died_at("100", "111", step_name=name)
        sent = self._dispatches()
        self.assertEqual([(p["client_payload"]["reason"], p["client_payload"]["trigger_state"])
                          for p in sent],
                         [(rr.REASON_REVIEW_RETRY, rr.TRIGGER_STATE_REVIEW)])
        self.assertEqual(self._lane_writes(), [])
        self.assertEqual(pc.post_release(self._thread(), EPIC)[0], pc.POST_DIED)

        self._died_at("150", "222", step_name=name)
        self.assertEqual(len(self._dispatches()), 1, "a second death buys no third attempt")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        park = self._thread()[-1]
        self.assertIn("111", park)
        self.assertIn("222", park)
        self.assertTrue(park.rstrip().endswith(pc.REAPPROVE_HOW + "."), park[-200:])

    def test_review_sight_reads_planning_too(self):
        """Under DRE-5268 two plans can be read at the same moment, both in
        Planning; the sight step asks for the sight states so each sees the
        other."""
        epics = [
            {"identifier": OTHER_EPIC, "title": "The intake gate", "state": "Planning"},
            {"identifier": EPIC, "title": "Two critics", "state": "Planning"},
        ]
        self._shell("second critic — cross-epic sight", STUB_EPICS=json.dumps(epics))
        self.assertIn("epics-in-flight --sight", self._log())
        sight = open(os.path.join(self.tmp, "plan-critic-sight.md")).read()
        self.assertIn(f"{OTHER_EPIC} — The intake gate [Planning]", sight)
        self.assertNotIn(f"{EPIC} — Two critics", sight, "this epic drops itself")
        self.assertIn(pc.REVIEW_LANE, sight)

    def test_an_approved_epic_that_was_never_planned_is_planned_first(self):
        """The forgiving fallback, unchanged: In Progress with no children."""
        self._shell(
            "Route — plan or activate",
            subs={"${{ github.event.client_payload.trigger_state }}": "in progress"},
            STUB_KIDS="0",
        )
        self.assertEqual(self._outputs()["mode"], "plan")

    # --- 8: the round history is the pipeline's own ------------------------

    def test_a_stray_comment_cannot_forge_the_round_history(self):
        """The bound is counted out of comments on a card anyone on the team
        can comment on. Two comments carrying the marker line — no special
        access, and the standard's own worked example is one — used to be
        enough to make the second critic's real, serious finding read as "the
        budget is already spent", promoting the children to build anyway."""
        self._stray_comment(pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "forged"))
        self._stray_comment(pc.marker(pc.STAGE_POST, 2, pc.SEND_BACK, "forged again"))

        self._critic_writes(
            "post", pc.SEND_BACK,
            "DRE-9003 migrates a table but no card manufactures the operator step",
        )
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold",
                         "forged rounds overrode the critic's real rejection")
        self.assertEqual(out["round"], "1", "forged rounds were counted as rounds run")

        self._sent_back(out)
        log = self._log()
        self.assertNotIn("promote", log, "children promoted on a forged round count")
        self.assertIn("operator step", log)

    def test_a_stray_boundary_cannot_refund_the_budget(self):
        """The other direction: a comment carrying the `plan-cycle:` line used
        to hand a spent plan a fresh budget, so it could circle for as long as
        anyone kept posting one — the stuck-in-a-lane failure the bound exists
        to stop."""
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        # Round 2 finds round 1's gap still open (DRE-4115: that, not the
        # count alone, is what reaches the bound).
        self._critic_writes("post", pc.SEND_BACK,
                            "still no card manufactures the operator step",
                            extra="still-open: 1\n")
        self._shell("second critic — decision")
        # The bound is reached: after approval that is a park, not a release
        # (DRE-3088), and `bound=true` is the signal the park step reads.
        self.assertEqual(self._outputs()["bound"], "true")

        self._stray_comment(pc.cycle_marker(EPIC))
        self._critic_writes("post", pc.SEND_BACK, "and still none")
        self._shell("second critic — decision")
        self.assertEqual(self._outputs()["bound"], "true",
                         "a stray boundary reopened a loop the bound had closed")
        self.assertNotEqual(self._outputs()["round"], "1",
                            "a stray boundary handed the plan a fresh budget")

    # --- 8b: a record is a comment that says nothing else -------------------

    def _planner_write_up(self, record: str) -> str:
        """What the planner posts to this same epic, in the same thread, with
        the same key — plain English for the CEO, written by an LLM that has
        just read the epic's untrusted description and been told to explain
        this gate. Quoting the worked example is the obvious way to do that."""
        return (
            "Plan for DRE-2721 — two plan critics.\n\n"
            "We will review every plan twice: once before you read it, once "
            "after you approve it, and both reviews give up after two rounds "
            "so a plan can never circle forever. Each round is recorded on "
            "this card as a line like\n\n"
            f"{record}\n\n"
            "To start the build: move this epic to Todo again."
        )

    def test_a_planner_write_up_quoting_a_marker_forges_no_round(self):
        """Authorship alone was not narrow enough: the planner posts to this
        same thread through the same call and the same key. One quoted line in
        its write-up made the second critic's real, current rejection — a
        migration card with nobody to run the migration — read as "the budget
        is already spent", and the children promoted to build anyway."""
        self._pipeline_comment(self._planner_write_up(
            pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK, "an earlier round")))

        self._critic_writes(
            "post", pc.SEND_BACK,
            "DRE-9003 migrates a table but no card manufactures the operator step",
        )
        self._shell("second critic — decision")
        out = self._outputs()
        self.assertEqual(out["action"], "hold",
                         "a quoted marker overrode the critic's real rejection")
        self.assertEqual(out["round"], "1", "a quoted marker was counted as a round run")

        self._sent_back(out)
        log = self._log()
        self.assertNotIn("promote", log, "children promoted on a quoted round count")
        self.assertIn("operator step", log)

    def test_a_planner_write_up_quoting_the_boundary_refunds_nothing(self):
        self._critic_writes("post", pc.SEND_BACK, "no card manufactures the operator step")
        self._shell("second critic — decision")
        self._critic_writes("post", pc.SEND_BACK,
                            "still no card manufactures the operator step",
                            extra="still-open: 1\n")
        self._shell("second critic — decision")
        self.assertEqual(self._outputs()["bound"], "true")

        self._pipeline_comment(self._planner_write_up(pc.cycle_marker(EPIC)))
        self._critic_writes("post", pc.SEND_BACK, "and still none")
        self._shell("second critic — decision")
        self.assertEqual(self._outputs()["bound"], "true",
                         "a quoted boundary reopened a loop the bound had closed")

    def test_the_run_posts_its_records_as_comments_of_their_own(self):
        """The narrowing only holds because the run stopped writing records
        into prose. Both halves land on the epic, and only the bare one is
        read back as a round."""
        self._shell(
            "Route — plan or activate",
            subs={"${{ github.event.client_payload.trigger_state }}": "triage"},
        )
        self.assertEqual(self._thread()[-1], pc.cycle_marker(EPIC))
        self.assertNotIn(pc.CYCLE_PREFIX, self._thread()[-2])

        self._critic_writes("pre", pc.SEND_BACK, "DRE-9001 carries no acceptance criteria")
        self._shell("first critic — round 1 decision")
        self.assertEqual(
            self._record(),
            pc.marker(pc.STAGE_PRE, 1, pc.SEND_BACK,
                      "DRE-9001 carries no acceptance criteria"))
        self.assertNotIn(pc.MARKER_PREFIX, self._note())
        self.assertEqual(pc.send_backs(self._thread(), pc.STAGE_PRE), 1)

    # --- 5: the rate ------------------------------------------------------

    def test_the_send_back_rate_is_readable_from_what_the_run_wrote(self):
        self._critic_writes("post", pc.SEND_BACK, "a card references a table that does not exist")
        self._shell("second critic — decision")
        self._critic_writes("post", pc.PASS)
        self._shell("second critic — decision")
        rate = pc.rate(self._thread(), pc.STAGE_POST)
        self.assertEqual((rate["rounds"], rate["send_backs"]), (2, 1))
        self.assertAlmostEqual(rate["rate"], 0.5)
        # The run says it out loud too, so nobody has to go looking.
        self.assertIn("send-back rate", self._log().lower())

    # --- 6 + D3: cross-epic sight and a real collision ---------------------

    def test_the_sight_block_names_the_epics_in_flight(self):
        self._shell("second critic — cross-epic sight")
        sight = open(os.path.join(self.tmp, "plan-critic-sight.md")).read()
        self.assertIn(OTHER_EPIC, sight)
        self.assertIn("The intake gate", sight)
        self.assertIn("cannot see", sight.lower())

    def test_a_collision_between_two_epics_is_caught_here_and_counted(self):
        self._shell("second critic — cross-epic sight")
        sight = open(os.path.join(self.tmp, "plan-critic-sight.md")).read()
        self.assertIn(OTHER_EPIC, sight, "the critic could not have seen the other epic")

        # The critic's own output, naming the collision it found.
        self._critic_writes(
            "post", pc.SEND_BACK,
            f"DRE-9004 rewrites scripts/reconcile.py, which {OTHER_EPIC} is already "
            "rewriting in flight — one of them will lose its changes",
            extra="collisions: 1\n",
        )
        self._shell("second critic — decision")
        self.assertEqual(self._outputs()["action"], "hold")

        self.assertIn(OTHER_EPIC, self._note())
        self.assertIn("reconcile.py", self._note())

        counts = pc.collision_counts(self._thread())
        self.assertEqual(counts["caught_at_review"], 1)
        self.assertEqual(counts["found_later"], 0)

        # A collision that escapes to Backlog is the tripwire, and it lands in
        # the OTHER counter — the two are never mixed.
        late = self._thread() + [
            pc.late_collision_marker(EPIC, OTHER_EPIC, "both edited config/lane-contract.json")
        ]
        self.assertEqual(pc.collision_counts(late),
                         {"caught_at_review": 1, "found_later": 1})

    # --- 12: one round, every finding (DRE-3251) --------------------------

    def test_a_round_with_three_findings_reports_all_three_in_one_pass(self):
        """The whole of DRE-3251, walked through plan.yml's own shell.

        DRE-3164 spent four rounds, three parks and four CEO approvals on four
        findings the critic had all seen in round 1. Here the critic writes
        three in one result file, and the run must produce ONE marker carrying
        the first line, a note carrying all three, and a step output the
        re-plan's prompt can interpolate as a list.
        """
        self._critic_writes(
            "post", pc.SEND_BACK,
            "the deploy-lag cards collide with One River's DRE-3116/3117",
            extra=("1. DRE-3210 is already shipped — a Done child read as work\n"
                   "2. three cards cite a 07:00 PT precedent that does not exist "
                   "(DRE-3212, DRE-3214)\n"),
        )
        self._shell("second critic — decision")

        # The record is one line and carries the FIRST finding only — the
        # marker, the bound and the sweep all read that line and nothing else.
        self.assertEqual(len(self._record().strip().splitlines()), 1)
        self.assertEqual(pc.parse_markers([self._record()])[0]["reason"],
                         "the deploy-lag cards collide with One River's DRE-3116/3117")
        self.assertNotIn("DRE-3210", self._record())

        # The note beside it carries every one of them, with their cards.
        note = self._note()
        for card in ("DRE-3116/3117", "DRE-3210", "DRE-3212", "DRE-3214"):
            self.assertIn(card, note)

        # ...and so does the step output the re-plan's prompt reads. It is the
        # ONE multi-line output here, so it travels as a heredoc block — read
        # the raw file, because `_outputs` only models `key=value` lines.
        raw = open(self.gho).read()
        self.assertIn("findings_count=3", raw)
        self.assertRegex(raw, r"(?m)^findings<<EOF-[0-9a-f]{32}$")
        for finding in ("1. the deploy-lag cards collide",
                        "2. DRE-3210 is already shipped",
                        "3. three cards cite a 07:00 PT precedent"):
            self.assertIn(finding, raw)
        # The delimiter closes the block and nothing else is defined after it.
        delim = re.search(r"(?m)^findings<<(EOF-[0-9a-f]{32})$", raw).group(1)
        self.assertEqual(raw.count(delim), 2)
        self.assertTrue(raw.rstrip().endswith(delim))

    # --- fail-soft --------------------------------------------------------

    def test_a_crashed_critic_does_not_hold_the_plan(self):
        """console-honesty rule 1: a critic that produced nothing has not
        rejected anything, and must not strand the epic."""
        self._shell("second critic — decision")  # no result file written at all
        out = self._outputs()
        self.assertEqual(out["action"], "proceed")
        self.assertEqual(out["result"], pc.NO_RESULT)


# --- DRE-5299: the review-mode re-plan carries the plan artifact -------------
#
# Two steps of plan.yml's own shell, walked with CriticWalk's harness: the
# published-source read the re-plan starts from, and the re-check that runs the
# plan route's gates over the revision. Real `plan_artifact.py`,
# `proof_and_demo.py` and `plan_critic.py`; Linear, the child-card validator
# and the verdict stamper are recording stubs.

from test_plan_artifact_scenario import V1 as VALID_ARTIFACT  # noqa: E402
from test_proof_and_demo import _plan as proof_plan  # noqa: E402

import plan_artifact as pa  # noqa: E402

PUBLISHED_SOURCE = "Plan artifact — published source"
REVIEW_RECHECK = "Re-check the revised plan — review mode"

VALIDATE_STUB = '''#!/usr/bin/env python3
import os, sys
with open(os.environ["STUB_LOG"], "a") as f:
    f.write("validate " + " ".join(sys.argv[1:]) + "\\n")
sys.exit(int(os.environ.get("STUB_VALIDATE_RC", "0")))
'''


class ReviewReplanArtifactWalk(unittest.TestCase):
    """The published source the re-plan starts from, and the gates the revision
    has to pass before anything reviews it again or publishes it."""

    setUp_critic = CriticWalk.setUp
    _stub = CriticWalk._stub
    _shell = CriticWalk._shell
    _outputs = CriticWalk._outputs
    _log = CriticWalk._log
    _records = CriticWalk._records
    _thread = CriticWalk._thread

    def setUp(self):
        self.setUp_critic()
        # The whole pipeline checkout, as the run has it: the gates import
        # their siblings and read config/ and agents.yaml at import time.
        # The stubs are written back over the real modules afterwards.
        scripts = os.path.join(self.pipeline, "scripts")
        shutil.copytree(SCRIPTS, scripts, dirs_exist_ok=True)
        shutil.copytree(os.path.join(ROOT, "config"),
                        os.path.join(self.pipeline, "config"), dirs_exist_ok=True)
        shutil.copy(os.path.join(ROOT, "agents.yaml"),
                    os.path.join(self.pipeline, "agents.yaml"))
        self._stub("linear_ops.py", LINEAR_STUB)
        self._stub("door_reads.py", DOOR_READS_STUB)
        self._stub("hold.py", HOLD_STUB)
        self._stub("reconcile.py", RECONCILE_STUB)
        self._stub("epic_cap.py", EPIC_CAP_STUB)
        self._stub("plan_child_verdicts.py", CHILD_VERDICT_STUB)
        self._stub("validate_card.py", VALIDATE_STUB)
        self.artifact = os.path.join(self.tmp, "plan-artifact.md")
        self.portal = os.path.join(self.tmp, ".plan-portal")

    # --- the published source ----------------------------------------------

    def _publish_page(self, text: str = VALID_ARTIFACT):
        """The portal as `plan_artifact.publish` leaves it: page and source."""
        pa.publish(text, EPIC, self.portal)

    def _read_source(self, checkout: str):
        out = self._shell(PUBLISHED_SOURCE, CHECKOUT=checkout)
        return self._outputs().get("found"), out

    def test_a_published_page_is_the_revision_s_starting_text(self):
        self._publish_page()
        found, _ = self._read_source("success")
        self.assertEqual(found, "true")
        self.assertEqual(open(self.artifact).read(), VALID_ARTIFACT)
        self.assertFalse(os.path.exists(self.portal),
                         "the portal checkout leaves the planner's workspace")

    def test_a_portal_with_no_page_for_this_epic_is_written_fresh(self):
        pa.publish(VALID_ARTIFACT, OTHER_EPIC, self.portal)
        found, out = self._read_source("success")
        self.assertEqual(found, "false")
        self.assertFalse(os.path.exists(self.artifact))
        self.assertIn("fresh", out.stdout)

    def test_no_portal_configured_is_written_fresh(self):
        found, out = self._read_source("skipped")
        self.assertEqual(found, "false")
        self.assertFalse(os.path.exists(self.artifact))
        self.assertIn("fresh", out.stdout)

    def test_a_checkout_that_failed_is_written_fresh(self):
        # Whatever a failed checkout left on disk is not read.
        self._publish_page()
        found, out = self._read_source("failure")
        self.assertEqual(found, "false")
        self.assertFalse(os.path.exists(self.artifact))
        self.assertIn("fresh", out.stdout)

    def test_both_re_plan_prompts_name_the_found_case_and_the_fresh_case(self):
        for name in ("Re-plan after the second critic sent it back",
                     "Re-plan after the second critic sent it back — on the next rung"):
            doc = yaml.safe_load(open(WF).read())
            (s,) = [x for x in doc["jobs"]["plan"]["steps"] if x.get("name") == name]
            prompt = s["with"]["prompt"]
            with self.subTest(step=name):
                self.assertIn("${{ steps.pubsrc.outputs.found }}", prompt)
                self.assertIn("${{ steps.pubsrc.outcome }}", prompt)
                self.assertIn("`true`", prompt)
                self.assertIn("NO previous artifact on disk", prompt)
                self.assertIn("standards/plan-artifact.md", prompt)
                self.assertIn("ledger-check", prompt)

    # --- the re-check --------------------------------------------------------

    def _recheck(self, children: list, expect_rc: int, outcome: str = "success",
                 **env):
        return self._shell(REVIEW_RECHECK, expect_rc=expect_rc,
                           STUB_DETAIL=json.dumps(children),
                           REPLAN_OUTCOME=outcome, **env)

    def _lane_writes(self) -> list[str]:
        return [line for line in self._log().splitlines()
                if line.startswith(("state ", "add-label "))]

    def test_a_revision_that_passes_every_gate_is_stamped_and_moves_nowhere(self):
        with open(self.artifact, "w") as f:
            f.write(VALID_ARTIFACT)
        self._recheck(proof_plan(), 0)
        self.assertEqual(self._outputs().get("ok"), "true")
        log = self._log()
        self.assertIn("validate check-children " + EPIC, log)
        self.assertIn("stamp-verdicts stamp --epic " + EPIC, log)
        self.assertEqual(self._lane_writes(), [])
        self.assertNotIn("comment ", log)

    def test_a_revision_whose_proof_card_is_not_last_parks_in_triage(self):
        with open(self.artifact, "w") as f:
            f.write(VALID_ARTIFACT)
        kids = proof_plan(order=["DRE-9091", "DRE-9001", "DRE-9002", "DRE-9003"])
        self._recheck(kids, 1)
        self.assertEqual(self._outputs().get("ok"), "false")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        log = self._log()
        self.assertNotIn("stamp-verdicts", log)
        self.assertNotIn("state Green Light", log)
        self.assertNotIn("state Planning", log)
        thread = self._thread()
        self.assertEqual(len(thread), 2, thread)
        self.assertIn("is not the epic's last child", thread[0])
        self.assertIn("proof", thread[-1].lower())
        # The proof check's own note says Planning — the plan route's lane —
        # so the park note says which lane is true.
        self.assertIn("parks in Triage instead", thread[-1])
        self.assertTrue(thread[-1].rstrip().endswith(pc.REAPPROVE_HOW + "."),
                        thread[-1][-200:])
        # The label is on before the move, and the note follows both.
        lines = log.splitlines()
        self.assertLess(lines.index("add-label needs-human"), lines.index("state Triage"))
        self.assertGreater(max(i for i, x in enumerate(lines) if x.startswith("comment ")),
                           lines.index("state Triage"))

    def test_a_revision_with_no_artifact_names_the_re_plan_that_did_not_finish(self):
        # The fresh case, and the re-plan died before it wrote anything: the
        # artifact check refuses a missing file, and the note says why.
        self._recheck(proof_plan(), 1, outcome="failure")
        self.assertEqual(self._outputs().get("ok"), "false")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        note = self._thread()[-1]
        self.assertIn("plan artifact", note)
        self.assertIn("did not finish", note)
        self.assertNotIn("stamp-verdicts", self._log())

    def test_a_re_plan_killed_by_the_token_renewal_is_re_run_not_parked(self):
        # DRE-5856: run 37328397948's re-plan died on `API Error: 401 OAuth
        # access token has been revoked`, two seconds after the console renewed
        # the Claude chain — and this step parked the epic in Triage with
        # `needs-human`, which made the medic decline its one retry. The
        # second critic's send-back is already on the thread, as it was then.
        with open(self.thread_path, "w") as f:
            json.dump([{"body": pc.marker(pc.STAGE_POST, 1, pc.SEND_BACK,
                                          "no card manufactures the operator step"),
                        "authored_by_pipeline": True, "created_at": STUB_NOW}], f)
        rotation = os.path.join(ROOT, "tests", "fixtures",
                                "credential-rotation-37328397948.json")
        self._recheck(proof_plan(), 1, outcome="failure", REPLAN_EXEC=rotation)
        self.assertEqual(self._outputs().get("ok"), "false")
        # Not parked: no label, no lane move — the run is red for the medic.
        self.assertEqual(self._lane_writes(), [])
        self.assertNotIn("needs-human", self._log())
        self.assertNotIn("stamp-verdicts", self._log())
        thread = self._thread()
        note = thread[-2]
        self.assertIn("renew", note)
        self.assertIn("medic", note)
        self.assertNotIn("Triage", note)
        # The planner never got to revise, so the re-run's critic reads the
        # plan as a fresh attempt: the send-back above is not counted against
        # the bound, which would otherwise park the unrevised plan as "held
        # twice and not settled".
        self.assertEqual(thread[-1], pc.cycle_marker(EPIC))
        cycle = pc.current_cycle(self._records(), EPIC)
        self.assertEqual(pc.send_backs(cycle, pc.STAGE_POST), 0)

    def test_a_re_plan_that_died_on_anything_else_still_parks(self):
        # The same 401 that says "expired" is the chain NOT renewing — not
        # what a re-run on the current token fixes — so it parks as before.
        # The real CLI retries the 401 before it gives up, so the record
        # carries that retry event, as the incident's does.
        expired = os.path.join(self.tmp, "expired.json")
        with open(expired, "w") as f:
            json.dump([{"type": "system", "subtype": "api_retry", "attempt": 1,
                        "error_status": 401, "error": "authentication_failed"},
                       {"type": "result", "subtype": "success", "is_error": True,
                        "api_error_status": 401,
                        "result": "API Error: 401 OAuth access token has expired."}], f)
        self._recheck(proof_plan(), 1, outcome="failure", REPLAN_EXEC=expired)
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        self.assertNotIn(pc.cycle_marker(EPIC), self._thread())

    def test_invalid_children_park_before_any_other_gate_runs(self):
        with open(self.artifact, "w") as f:
            f.write(VALID_ARTIFACT)
        self._recheck(proof_plan(), 1, STUB_VALIDATE_RC="1")
        self.assertEqual(self._outputs().get("ok"), "false")
        self.assertEqual(self._lane_writes(), ["add-label needs-human", "state Triage"])
        self.assertIn("child card", self._thread()[-1])
        self.assertNotIn("stamp-verdicts", self._log())


if __name__ == "__main__":
    unittest.main()
