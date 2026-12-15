"""RED-first tests for the `scripts unit tests` job's WALL CLOCK (DRE-3130
review round 1, measured 2026-09-05).

The fourth sibling of `test_verify_turn_budget.py`, `test_fix_turn_budget.py`
and `test_critic_turn_budget.py`. Same defect, different resource: there the
ceiling was turns, here it is minutes.

WHAT WAS MEASURED, not inferred. This PR's own run, 33987398284, head
`7a04ad3e367f76b633841eedd7aa21d1f6ac9913`:

    2026-09-05T19:37:17Z  6277 passed, 1 skipped, 649 subtests passed
                          in 299.47s (0:04:59)
    2026-09-05T19:37:17Z  ##[error]The operation was canceled.
    ANNOTATION: The job has exceeded the maximum execution time of 5m0s

Every test passed. The job was killed four seconds after the suite finished
saying so, and the required check went red on a green suite.

THE DISTRIBUTION IS THE ARGUMENT. The `scripts unit tests` job on the fifteen
`main` runs before this one, longest and shortest:

    4m44s  run 33934938873  2026-09-05T01:02:52Z -> 01:07:36Z   cap: 5m0s
    3m11s  run 33919788755  2026-09-04T21:09:53Z -> 21:13:04Z

So the cap already sat 16 seconds above the longest real run, while run-to-run
spread on that same suite was 93 seconds — nearly six times the remaining
headroom. The job was one unlucky runner from red on any commit, and had been
for some time.

THIS BRANCH IS NOT THE CAUSE, and that is why the remedy is the clock. Timed
locally on the same machine, back to back:

    merge base 8b29fac : 6251 passed ... in 173.21s (0:02:53)
    this branch 7a04ad3: 6277 passed ... in 175.56s (0:02:55)

    tests/test_redispatch_standing_verdict.py alone: 24 passed in 0.22s

A 2.3-second addition — 1.3% — cannot be what crossed a 93-second spread. The
new suite is the last straw on a budget that ran out, not the weight.

HONEST LIMIT OF THIS EVIDENCE: fifteen runs, one repo, one week, and the suite
keeps growing (6251 -> 6277 in this PR alone). That is enough to prove the cap
sits inside the distribution; it is NOT enough to fit a precise new number. So
the assertions below demand real headroom over the observed maximum rather
than a fitted value — deliberately generous, because a wall clock costs
nothing when unused and costs a whole review round when it bites.

IT BIT AGAIN AT 10 MINUTES (DRE-3991 review round 1, measured 2026-09-15), and
the growth this docstring predicted is the whole of the reason: 6,277 tests
then, 9,594 now. Run 34993126917 (job 104462553529) printed

    2026-09-15T16:19:04Z  5 failed, 9594 passed, 2 skipped,
                          896 subtests passed in 593.37s (0:09:53)
    2026-09-15T16:19:05Z  ##[error]The operation was canceled.
    ANNOTATION: The job has exceeded the maximum execution time of 10m0s

and the distribution is again the argument. The `scripts unit tests` job on
the fifteen `main` runs before it, longest and shortest:

    9m08s  run 34871402677  2026-09-14T16:53:41Z -> 17:02:49Z   cap: 10m0s
    6m04s  run 34931087544  2026-09-15T05:01:35Z -> 05:07:39Z

52 seconds of headroom against 184 seconds of run-to-run spread — the 16-vs-93
shape above, one cap later. THIS BRANCH IS NOT THE CAUSE either: its three new
test files run in 10.87s together, timed locally. The constants below are
re-measured to that window, so these assertions are stricter now than they
were, not looser.

AND AT 20 MINUTES (DRE-5179 review round 2, measured 2026-09-30) — this time on
`main` first. Three of main's own runs that morning were cancelled at the cap
with their result printed or about to be:

    run 36675466692  13077 passed ... in 1178.10s (0:19:38)   cancelled 20m0s
    run 36678331201  13136 passed ... in 1181.81s (0:19:41)   cancelled 20m5s
    run 36683794636  (still at 88%)                           cancelled 20m17s

and this PR's run 36692848704 (job 109813822031) followed the same line:

    2026-09-30T09:16:24Z  13222 passed, 2 skipped, 1808 subtests passed
                          in 1195.01s (0:19:55)
    2026-09-30T09:16:24Z  ##[error]The operation was canceled.
    ANNOTATION: The job has exceeded the maximum execution time of 20m0s

The fifteen green `main` runs before them, longest and shortest:

    19m32s  run 36668478468  2026-09-30T04:21:42Z -> 04:41:14Z   cap: 20m0s
    13m15s  run 36661280696  2026-09-30T02:45:17Z -> 02:58:32Z

28 seconds of headroom against 377 seconds of spread — the same shape a third
time. 9,594 tests then, 13,222 now. A branch whose main is already cancelled
at the cap cannot be what crossed it; the constants below are re-measured to
this window.

AND AT 40 MINUTES (DRE-5839, measured 2026-10-04) — this time without a single
result printed. PR #721 (DRE-5807) ran the job twice and lost it twice, with no
test failed in either log:

    job 111533604660  2026-10-04T21:17:20Z -> 21:57:35Z  canceled 40m15s at 73%
    job 111542354301  2026-10-04T22:03:19Z -> 22:43:35Z  canceled 40m16s at 76%
                      (the rerun, run 37235481401 attempt 2)

At 76% after 40 minutes, that suite needed roughly 53 minutes to finish. The
34 most recent finished runs of this job on any branch took 23.2 to 38.0
minutes (1392s to 2283s). The forty most recent `main` runs, longest and
shortest:

    39m21s  run 37155389278  2026-10-03T21:31:16Z -> 22:10:37Z   cap: 40m0s
    19m55s  run 37097815047  2026-10-03T04:49:32Z -> 05:09:27Z

39 seconds of headroom against 1,166 seconds of spread — the same shape a
fourth time. 80 is ~2x that longest run, the same rule, and it clears 2x by
only 78 seconds. DRE-5838 (split the suite into parallel parts) is the real
fix: this cap has now doubled four times in a month (5 to 10 to 20 to 40 to
80), and a clock that has to double every week is measuring the suite, not
limiting it. The constants below are re-measured to this window.

AND THEN SPLIT (DRE-5838, 2026-10-04). The job no longer runs the whole suite in
one runner: `unit` is a matrix of parts, each handed a share of the test files
by `scripts/unit_test_parts.py`, and a separate job keeps the required check
name `scripts unit tests` (`tests/test_unit_test_parts.py`). So the clock below
is a PART's clock, and the arithmetic is the same rule applied to a part: the
heaviest part's predicted share of the longest whole-suite run, doubled. The
whole-suite measurements above stay — they are what a part's share is a share
of.

AND THEN JUDGED FROM THE RECORD (DRE-10743, measured 2026-12-14). Six parts
had held since DRE-9231 (2026-11-05), and the 2x rule above still passed: it
scaled the heaviest part's share of a whole-suite run measured on 2026-10-04,
a figure the suite had long outgrown. The record told the truth instead.
`config/unit-test-durations.json`, measured from nightly run 48284261818 on
2026-12-09, held about 130 minutes of test work, so six even parts were each
predicted at 21.7 minutes (15.6 when DRE-9231 chose six). On ten main runs the
slowest part rotated among all six, ran up to about 1.35x its prediction, and
passed 25 minutes on eight of the ten:

    run 49173854756  p4 29.4  p2 28.7  p3 25.6  p1 22.8  p5 21.4  p6 18.9
    run 49165035561  p4 29.4  p3 25.7  p1 24.0  p5 23.4  p6 22.0  p2 18.2
    run 49157673007  p5 29.4  p3 26.2  p2 24.0  p4 20.9  p1 16.4  p6 15.9

and both runs of PR #1769 lost part 4 at the 30-minute cap with no test failed
(run 49390225212 at 99%, run 49398118657 at 91%). In the second, part 4's
files took 29.0 minutes against 21.0 recorded for the same files, spread
across them rather than in one. The suite had outgrown six parts.

The record also misses what comes before a part's first result line:
`_measure_log` starts timing there. In both canceled part-4 jobs that line
came 73 seconds into the job (about 10 seconds of checkout and install, then
about 62 of pytest collection), so the rule adds `SETUP_SECONDS`.

One file set a floor under the parts: `tests/test_green_light_rows.py`,
recorded at 973.36 seconds (16.2 minutes). The splitter never divides a file,
so from nine parts up every count predicted the same 16.2-minute heaviest
part. DRE-10743 split it along its class lines into two files of about eight
minutes each, and the parts went from six to ten.

So the rule is now the record's, re-judged on every pull request that changes
it, the nightly refresh's included: the heaviest part the record predicts at
the workflow's part count, plus `SETUP_SECONDS`, must not pass
`PREDICTION_SHARE` (60%) of the part's clock — 18 of 30 minutes. The worst
part above ran about 1.35x its prediction, and 18 x 1.35 is about 24.5, so a
prediction at 60% keeps the worst runner inside 25 of 30. It goes red while
real runs are still about five minutes inside the cap, not when one is
canceled. The 2x and spread assertions, and the 2026-10-04 whole-suite
figures they scaled, are gone.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import unit_test_parts  # noqa: E402
WORKFLOWS = REPO / ".github" / "workflows"

WORKFLOW = "tests.yml"
JOB = "unit"

#: What a part spends before its first test result line, which the record
#: does not count: `unit_test_parts._measure_log` starts timing at the first
#: result. Both canceled part-4 jobs on PR #1769 (runs 49390225212 and
#: 49398118657) printed that line 73 seconds after the job started — about 10
#: seconds of checkout and install, then about 62 of pytest collection.
SETUP_SECONDS = 75

#: The share of a part's clock its predicted seconds, setup included, may
#: reach. The worst part on ten main runs (2026-12) ran about 1.35x its
#: prediction; at 60% of 30 minutes, 18 x 1.35 is about 24.5, inside 25 of 30.
PREDICTION_SHARE = 0.60

#: The record as it stood before DRE-10743 — six parts, and
#: `tests/test_green_light_rows.py` still one file — with the test files
#: pytest collected from that tree. Pinned so the rule is shown to bite on the
#: figures that canceled PR #1769's part 4, however the live record moves.
BEFORE_DRE_10743 = REPO / "tests" / "fixtures" / "unit-test-durations-before-dre-10743.json"
PARTS_BEFORE_DRE_10743 = 6


def _timeout_minutes(workflow: str, job: str) -> int:
    doc = yaml.safe_load((WORKFLOWS / workflow).read_text())
    t = doc["jobs"][job].get("timeout-minutes")
    assert t is not None, (
        f"{workflow} job {job!r} declares no timeout-minutes — GitHub then "
        f"applies its 360-minute default, which is not a budget anyone chose"
    )
    return int(t)


def test_the_unit_job_declares_a_wall_clock():
    """A cap nobody chose is not a budget. Pinned so the fix below cannot be
    'fixed' by deleting the line and inheriting GitHub's 6-hour default."""
    assert _timeout_minutes(WORKFLOW, JOB) > 0


def _part_count() -> int:
    doc = yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())
    return len(doc["jobs"][JOB]["strategy"]["matrix"]["part"])


def heaviest_part_seconds(files: list[str], measured: dict[str, float],
                          of: int) -> float:
    """The heaviest of `of` parts, in the record's seconds, as
    `unit_test_parts.assign` splits `files` — what `list` would hand out."""
    weights = unit_test_parts.weigh(files, measured)
    split = unit_test_parts.assign(files, of, measured)
    return max(sum(weights[f] for f in part) for part in split)


def predicted_seconds(files: list[str], measured: dict[str, float],
                      of: int) -> float:
    """The heaviest part's predicted wall clock: its record seconds plus the
    setup and collection the record does not count."""
    return heaviest_part_seconds(files, measured, of) + SETUP_SECONDS


def budget_seconds(timeout_minutes: int) -> float:
    """The most a part may be predicted at: 60% of its clock."""
    return PREDICTION_SHARE * timeout_minutes * 60


def test_the_heaviest_part_with_its_setup_stays_within_sixty_percent_of_the_cap():
    """THE rule (DRE-10743). The heaviest part the record predicts at the
    workflow's own part count, plus `SETUP_SECONDS`, is at most 60% of the
    `unit` job's `timeout-minutes`. Red on whichever pull request pushes the
    prediction past it — usually the nightly durations refresh's, where the
    record changes — while real runs are still about five minutes inside the
    cap. The remedy is more parts, or a heavy file split, never a longer clock.
    """
    of = _part_count()
    wall = _timeout_minutes(WORKFLOW, JOB)
    predicted = predicted_seconds(
        unit_test_parts.discover(REPO),
        unit_test_parts.load_weights(unit_test_parts.DURATIONS), of)
    assert predicted <= budget_seconds(wall), (
        f"{WORKFLOW} job {JOB!r}: the heaviest of {of} parts is predicted at "
        f"{predicted / 60:.1f} minutes ({SETUP_SECONDS}s of setup included), "
        f"more than {PREDICTION_SHARE:.0%} of its {wall}-minute cap "
        f"({budget_seconds(wall) / 60:.0f} minutes). A slow runner takes about "
        f"1.35x the prediction; add a part to `matrix.part` and `PARTS`, or "
        f"split the heaviest test file.")


def test_the_rule_bites_on_the_record_that_canceled_part_4():
    """Fed the record as it stood before DRE-10743, at six parts, the rule
    fails: 21.7 minutes predicted, plus 75 seconds, is 77% of 30. Those are
    the figures under which both runs of PR #1769 lost part 4 at the cap."""
    before = json.loads(BEFORE_DRE_10743.read_text(encoding="utf-8"))
    heaviest = heaviest_part_seconds(
        before["files"], before["seconds"], PARTS_BEFORE_DRE_10743)
    assert round(heaviest / 60, 1) == 21.7, heaviest
    predicted = heaviest + SETUP_SECONDS
    assert round(predicted / (30 * 60), 2) == 0.77
    assert predicted > budget_seconds(30)


def test_the_setup_seconds_are_counted():
    """A part the record alone puts inside the budget, but not once its setup
    is added, is over it. Two files, two parts, one file each."""
    budget = budget_seconds(30)
    weight = budget - SETUP_SECONDS + 1
    files = ["tests/test_a.py", "tests/test_b.py"]
    measured = {f: weight for f in files}
    assert heaviest_part_seconds(files, measured, 2) <= budget
    assert predicted_seconds(files, measured, 2) > budget


def test_the_aggregate_job_declares_a_wall_clock_too():
    """The job carrying the required name waits on the parts, then runs the
    static checks. It needs its own cap, or it inherits GitHub's six hours."""
    doc = yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())
    named = [k for k, j in doc["jobs"].items()
             if j.get("name") == "scripts unit tests"]
    assert len(named) == 1, named
    assert _timeout_minutes(WORKFLOW, named[0]) > 0
