"""RED-first tests for the VERIFIER's turn budget (measured 2026-08-19).

The third sibling of ``test_critic_turn_budget.py`` (DRE-2422) and
``test_fix_turn_budget.py`` (DRE-2533). Same defect, third agent.

WHAT WAS MEASURED, not inferred. agent-bureau PR #2064's verify run:

    attempt 1: "subtype": "error_max_turns", "is_error": true,
               "num_turns": 81, "total_cost_usd": 3.898     -> NO VERDICT
    backoff  : 120s
    retry    : "subtype": "success", "num_turns": 77,
               "total_cost_usd": 2.921                      -> PASS

`verify.yml` gives attempt 1 **80** turns and the retry **120**. So attempt 1
was cut off ONE TURN past its ceiling, while doing nothing wrong: no rate
limit, no infra fault, no hang. It simply needed 81 and was allowed 80.

**The retry then finished in 77 — BELOW the ceiling that denied attempt 1.**
The work was never too big for 80-ish turns; the spread between two runs on
byte-identical content (77 vs 81, the content hash was `92d4e99b` both times)
is about as wide as the margin the ceiling leaves.

THE DISTRIBUTION IS THE ARGUMENT. First-attempt turn counts, agent-bureau,
2026-08-19:

    7, 61, 65, 81        ceiling: 80

The ceiling sits INSIDE the range of real work. Three passed — two of them at
61 and 65, i.e. with 15 and 19 turns of headroom. By the standard DRE-2422
set ("a run that SUCCEEDS at 41 has exactly zero margin left"), that is
already too tight. The 81 is the one that got caught; the 65 was one
unlucky exploration from the same fate.

Three of four passing first try is exactly why this survived unnoticed: not
broken every time, just often enough to be expensive and rarely enough to
look like bad luck.

THE COST, per PR, when the ceiling bites:

    $3.90 and 14.1 minutes of inference, discarded, for $2.92 of useful work.

And the wall-clock consequence measured on #2064: APPROVE -> merge took
**48m22s**, of which verify was ~47 — two GitHub job attempts, each running a
doomed 80-turn attempt before its 120-turn retry. With attempt 1 able to
finish, the same merge is ~11 minutes. CI was 3m55s and never the problem.

HONEST LIMIT OF THIS EVIDENCE: four data points, one repo. portico, vericorr
and atlas returned no verify runs carrying turn counts in the sampled window.
That is enough to prove the ceiling sits inside the distribution; it is NOT
enough to tune a precise new number. So the assertions below demand real
headroom over the observed maximum rather than a fitted value — deliberately
generous, because the sample is thin and a ceiling costs nothing when unused.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

# The highest FIRST-ATTEMPT turn count observed (agent-bureau PR #2064). It
# died at this number against a ceiling of 80.
OBSERVED_MAX_FIRST_ATTEMPT = 81

# The turn count the RETRY needed for the same content, once allowed 120. Proof
# the work fits comfortably above the old ceiling rather than being unbounded.
OBSERVED_RETRY_SUCCESS = 77

_TURNS_RE = re.compile(r"--max-turns\s+(\d+)")


def _step(workflow: str, job: str, step_id: str) -> dict:
    doc = yaml.safe_load((WORKFLOWS / workflow).read_text())
    for step in doc["jobs"][job]["steps"]:
        if step.get("id") == step_id:
            return step
    raise AssertionError(
        f"no step id={step_id!r} in {workflow} job {job!r} — if the step was "
        f"renamed, update this test rather than deleting it; the budget it "
        f"pins is what stops a doomed first attempt being paid for on every PR"
    )


def _max_turns(workflow: str, job: str, step_id: str) -> int:
    args = _step(workflow, job, step_id)["with"]["claude_args"]
    m = _TURNS_RE.search(args)
    assert m, f"{workflow}:{step_id} declares no --max-turns: {args!r}"
    return int(m.group(1))


def _timeout_minutes(workflow: str, job: str) -> int:
    doc = yaml.safe_load((WORKFLOWS / workflow).read_text())
    t = doc["jobs"][job].get("timeout-minutes")
    assert t is not None, (
        f"{workflow} job {job!r} declares no timeout-minutes — GitHub then "
        f"applies its 360-minute default, which is not a budget anyone chose"
    )
    return int(t)


def test_the_first_attempt_clears_the_observed_maximum_with_headroom():
    """THE defect. Attempt 1 ran at 80 while real work reached 81.

    A first attempt that cannot finish is not a cheap probe — it is a full
    agent run charged in money and wall clock, producing nothing. It must
    clear the observed maximum with margin, not sit inside the distribution.
    """
    first = _max_turns("verify.yml", "verify", "verifier")
    assert first > OBSERVED_MAX_FIRST_ATTEMPT, (
        f"verify attempt 1 runs with --max-turns {first}, but a real first "
        f"attempt reached {OBSERVED_MAX_FIRST_ATTEMPT} turns and died one turn "
        f"past its ceiling (PR #2064: $3.90 and 14.1 minutes, no verdict). "
        f"Observed first attempts: 7, 61, 65, 81 — the ceiling must sit ABOVE "
        f"that range, not inside it."
    )


def test_the_first_attempt_has_real_margin_over_a_known_good_run():
    """Not just above the maximum — above it with room.

    The retry finished the SAME content in 77 turns. Two runs on identical
    input differed by 4 turns, so a ceiling within a few turns of observed
    work is a coin flip rather than a limit. DRE-2422's standard: zero margin
    is not a budget.
    """
    first = _max_turns("verify.yml", "verify", "verifier")
    assert first >= OBSERVED_RETRY_SUCCESS * 1.5, (
        f"verify attempt 1 runs with {first} turns against known-good work at "
        f"{OBSERVED_RETRY_SUCCESS}. Run-to-run spread on byte-identical "
        f"content was 77 vs 81, so the margin must exceed that spread by a "
        f"wide margin — a ceiling is free when unused."
    )


def test_the_retry_stays_strictly_higher_than_the_first_attempt():
    """DRE-2429's invariant, preserved. A retry that exists to recover from
    exhausting a resource must come back with more of it — otherwise it
    re-runs the same review, on the same diff, into the same wall, and
    error_max_turns is DETERMINISTIC."""
    first = _max_turns("verify.yml", "verify", "verifier")
    retry = _max_turns("verify.yml", "verify", "verifier_retry")
    assert retry > first, (
        f"verify retry has {retry} turns and attempt 1 has {first}. The retry "
        f"must be STRICTLY higher or it cannot change the outcome."
    )


# DRE-13828. On 2026-12-27 a verify of an approved change got no verdict: the
# first try stopped at 120 steps and the job's 60 minutes cut off the second.
# First tries that day and the days before reached 105, 115 and 121 steps.
OBSERVED_MAX_DECEMBER = 121

# The pace is written once, in verify.yml, beside the numbers worked out from it.
_PACE_RE = re.compile(r"^\s*# PACE: (\d+) seconds a step$", re.M)
#: The pace recent runs took, 12 to 18 seconds a step for most of them.
MEASURED_PACE = 15
#: Checkout, logins, the product's own setup, the verdict and the last uploads.
AROUND_THE_TRIES_MINUTES = 8
#: A run that hangs may not hold a machine for hours.
CEILING_MINUTES = 110


def _pace() -> int:
    found = _PACE_RE.findall((WORKFLOWS / "verify.yml").read_text())
    assert len(found) == 1, f"verify.yml states its pace {len(found)} times, not once"
    return int(found[0])


def _time_limit_minutes(step_id: str) -> float:
    return int(_step("verify.yml", "verify", step_id)["env"]["BUREAU_CLAUDE_TIME_LIMIT_SECONDS"]) / 60


def _backoff_minutes() -> float:
    doc = yaml.safe_load((WORKFLOWS / "verify.yml").read_text())
    [step] = [s for s in doc["jobs"]["verify"]["steps"]
              if s.get("name") == "Back off before the verifier retry"]
    return int(re.search(r"^\s*sleep (\d+)$", step["run"], re.M).group(1)) / 60


def test_a_normal_long_run_finishes_the_first_time():
    first = _max_turns("verify.yml", "verify", "verifier")
    assert first >= OBSERVED_MAX_DECEMBER * 1.3


def test_the_pace_is_the_measured_one():
    assert _pace() >= MEASURED_PACE


def test_each_try_has_the_time_to_spend_its_steps():
    """A step limit the clock cannot reach is a raise on paper only."""
    for step_id in ("verifier", "verifier_retry"):
        steps = _max_turns("verify.yml", "verify", step_id)
        assert _time_limit_minutes(step_id) >= steps * _pace() / 60


def test_each_try_ends_before_the_step_does_and_the_step_before_the_job():
    """The try's own limit ends it in order, with a record. The step's limit is
    behind it, for a try that does not answer even that. Neither ends the job."""
    for step_id in ("verifier", "verifier_retry"):
        step = _step("verify.yml", "verify", step_id)
        assert _time_limit_minutes(step_id) < step["timeout-minutes"] <= _time_limit_minutes(step_id) + 2


def test_the_job_has_the_wall_clock_to_spend_both_budgets():
    """The job's limit cancels every step after it, the comment included, so it
    has to be longer than both tries at their longest, the wait between them and
    the work around them."""
    needed = (sum(_step("verify.yml", "verify", s)["timeout-minutes"] for s in ("verifier", "verifier_retry"))
              + _backoff_minutes() + AROUND_THE_TRIES_MINUTES)
    steps = sum(_max_turns("verify.yml", "verify", s) for s in ("verifier", "verifier_retry"))
    needed = max(needed, steps * _pace() / 60 + _backoff_minutes() + AROUND_THE_TRIES_MINUTES)
    wall = _timeout_minutes("verify.yml", "verify")
    assert wall >= needed, f"verify's job dies at {wall} minutes and needs {needed:.0f}"


def test_a_run_that_hangs_does_not_hold_a_machine_for_hours():
    assert _timeout_minutes("verify.yml", "verify") <= CEILING_MINUTES
