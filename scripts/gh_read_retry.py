#!/usr/bin/env python3
"""Run a read-path `gh` command, retrying a BRIEF rate-limit refusal (stdlib only).

This is the DRE-4109 seam — `reconcile.gh_read`'s retry, lifted out of the
sweep so a workflow step can use it too (DRE-4157). There is ONE copy of the
classifier, the attempt count and the backoff, and the sweep imports them from
here; the two callers cannot drift.

Why a workflow step needed it
-----------------------------
On 2026-09-17 → 18 the shared App installation (123249480) was throttled six
times while agent-fix.yml's "Resolve PR, mode, and attempt budget" step was
reading a pull request's comment thread (portico #582 first, run 35252920674).
`gh api` printed GitHub's error page on STDOUT and exited 1; the step piped
that straight into `jq`, which read the error as the comment record and died
on it (`Cannot index string with string "user"`, exit 5), and the run was red
for a reason that had nothing to do with the branch. The CEO's signed answer
on the card: notice the refusal, wait and retry the way the sweep does under
DRE-4109, and if it still cannot read, stop with a plain-English reason
instead of crashing.

What is retried, and what is not
--------------------------------
Only GitHub's rate-limit wording — `API rate limit exceeded`, `secondary rate
limit`, an HTTP 429 — because those are the refusals a wait actually fixes.
The OTHER 403, `Resource not accessible by integration`, is a permission
failure that no amount of waiting repairs, and retrying it would only deepen
the quota burn DRE-1921 was filed for; it fails at once, as does a 404 or a
network error. Three attempts, ~15s then ~45s: under a minute in the worst
case. An hourly bucket that is genuinely empty will NOT clear in that minute,
and that is the case the caller is meant to STOP on — loudly, with the reason
named, and never with a substitute that reads as data.

A question GitHub never answers is retried too (DRE-14296). Each attempt ends
at `TIMEOUT_SECONDS`, and one that ran out of time is asked again inside the
same three attempts and the same waits. It is not a rate-limit refusal, so
`rate_limited` stays False. `ask` is the same limit for a caller that asks once
and has its own answer for a failed read: the four in `reconcile.py`.

The CLI
-------
    gh_read_retry.py [--out FILE] gh api --paginate --slurp "repos/o/r/issues/N/comments?per_page=100"

The command is trailing argv and must start with `gh`, the way `timeout` or
`env` take theirs — so the workflow line still reads `gh api --paginate …` to
every guard that greps for one (tests/test_comment_record_pagination.py).

  - success: the answer goes to stdout, or to `--out FILE` (written only on
    success — a refused read leaves NO file for a caller to mistake for the
    record). Retry lines go to stderr, which is the run log, never the data.
  - a refusal that persists: one plain-English paragraph on stderr naming
    the command and the throttle, exit 75 — EX_TEMPFAIL, the code the sweep
    already uses for a quota exhaustion (`reconcile.RATE_LIMITED_EXIT`,
    DRE-2923). Under `bash -e` that stops the step where it stands.
  - a question that ran out of time on every attempt: one line on stderr
    saying so, exit 1.
  - any other failure: gh's stderr, exit 1, no wait.
  - GitHub's error body NEVER reaches stdout. That body on the data channel
    is the whole of the incident.

Test hook: `BUREAU_GH_READ_BACKOFF` — comma-separated seconds replacing the
backoff (the `claude_rate_limit_retry.py` / `dispatch_pool.py` hook shape), so
a harness can run the real step and the real retry without the real minute.
It changes the waits and nothing else.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess  # nosec B404 — fixed argv, the gh CLI
import sys
import time
from typing import Callable, Sequence

# The sweep steps' GitHub-call count (DRE-9509): installed here, at import, so
# every step script that imports this seam at its top counts its `gh` calls
# with no edit of its own. It does nothing in any other process. A lone copy
# of this file, as a workflow harness lays one out, has no counter beside it.
try:
    import gh_calls
except ImportError:  # pragma: no cover — a copy without its siblings
    gh_calls = None
if gh_calls is not None:
    gh_calls.install_for_main()

#: How many times a read is attempted when GitHub answers with a BRIEF refusal,
#: and how long it waits between attempts (DRE-4109). Three attempts, ~15s then
#: ~45s: under a minute of waiting in the worst case, which sits well inside
#: the sweep's 10-minute job timeout (and the fix job's 120), and long enough
#: that a secondary-rate-limit blip has cleared. An hourly bucket that is
#: genuinely empty will NOT clear in that minute — that read still fails, and
#: the caller still says so, which is exactly the "only tell me if it persists"
#: the CEO asked for (signed console answer, 2026-09-16).
ATTEMPTS = 3
BACKOFF_SECONDS = (15, 45)

#: How long one question to GitHub may go unanswered (DRE-14296) — the one
#: limit, for `read`'s attempts and for `ask`. Without it one unanswered
#: question held the sweep until its job's 10-minute limit.
#:
#: Why 60: a question that runs out of time on all three attempts costs
#: 3 × 60 s and the 60 s of waits, 4 minutes, which leaves the job 6. On
#: 2026-12-31 eight sweeps of this repository took 3 to 5 minutes from start to
#: finish. And the longest paged read still fits: the slowest measured that day,
#: a listing of 1,000 workflow runs (ten pages), took 19 s, and the sweep's own
#: listings took 5 s or less.
TIMEOUT_SECONDS = 60

#: The exit code given to a question that ran out of time, `timeout(1)`'s own;
#: `gh` never exits with it.
TIMED_OUT = 124

#: What every line this module logs opens with, and the words a line about a
#: question that ran out of time contains. The epic's proof reads both, and
#: `config/proof-reach.json` declares the tag.
LOG_PREFIX = "gh-read:"
RAN_OUT = "ran out of time"

#: The sweep's own exit code for a quota exhaustion (DRE-2923): 75 is
#: EX_TEMPFAIL, "the failure is temporary, try again later". Declared here
#: rather than imported from reconcile so a workflow step does not pay for a
#: 7,000-line import to read one integer; tests/test_gh_read_retry.py pins the
#: two equal.
RATE_LIMITED_EXIT = 75

#: GitHub's rate-limit wording, and ONLY that (DRE-4109). Deliberately narrower
#: than medic_classify's log-scanning patterns: this one decides whether to
#: spend another request, so it matches the refusals that a wait actually fixes.
#: The 429 alternative is anchored to an `http`/`status` word so a bare 429
#: inside an installation id or a PR number cannot match.
RATE_LIMIT_REFUSAL = re.compile(
    r"api rate limit exceeded"
    r"|secondary rate limit"
    r"|(?:http|status)\D{0,6}\b429\b",
    re.I,
)


def is_rate_limit_refusal(stderr: str) -> bool:
    """True iff `gh`'s stderr is GitHub declining THIS request for quota."""
    return bool(RATE_LIMIT_REFUSAL.search(stderr))


def backoff_seconds() -> tuple[float, ...]:
    """The waits between attempts — the module's numbers, or the test hook's."""
    raw = os.environ.get("BUREAU_GH_READ_BACKOFF", "").strip()
    if not raw:
        return BACKOFF_SECONDS
    return tuple(float(part) for part in raw.split(","))


class GhReadError(RuntimeError):
    """A read-path gh call failed — after retrying, if it was a throttle.

    `rate_limited` says which: True is a refusal that persisted past every
    attempt (or past the caller's budget), False is anything else, which was
    not retried at all — except a question that ran out of time, which was,
    and whose `returncode` is `TIMED_OUT`.
    """

    def __init__(self, message: str, *, returncode: int, stderr: str, rate_limited: bool):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr
        self.rate_limited = rate_limited


def _to_stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _attempt(args: Sequence[str], env: dict | None) -> subprocess.CompletedProcess:
    """`gh <args>` once, ended at `TIMEOUT_SECONDS`. One that ran out of time
    is a failed process (`TIMED_OUT`) with no stdout: whatever `gh` had printed
    by then is part of an answer, and part of an answer is not one."""
    try:
        return subprocess.run(  # nosec B603 B607 — fixed-arg gh call, shell=False
            ["gh", *args], capture_output=True, text=True, check=False, env=env,
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(
            ["gh", *args], TIMED_OUT, stdout="",
            stderr=f"{RAN_OUT}: no answer in {e.timeout:g}s",
        )


def ask(
    args: Sequence[str],
    *,
    env: dict | None = None,
    log: Callable[[str], None] = _to_stderr,
) -> subprocess.CompletedProcess:
    """Run `gh <args>` ONCE under the limit and return the finished process,
    for a caller with its own answer for a failed read (DRE-14296).

    A question that ran out of time comes back as any failed `gh` does — a
    non-zero `returncode`, the reason on `stderr`, nothing on `stdout` — after
    one line to `log`. That is stderr by default, because some of these callers
    are silent by design and none expects a line on stdout.
    """
    p = _attempt(args, env)
    if p.returncode == TIMED_OUT:
        log(f"{LOG_PREFIX} `gh {' '.join(args)}` {p.stderr} — not asked again")
    return p


def read(
    args: Sequence[str],
    *,
    may_retry: Callable[[], bool] | None = None,
    log: Callable[[str], None] = print,
    env: dict | None = None,
) -> str:
    """Run `gh <args>` and return its stdout (stripped), retrying a brief
    rate-limit refusal and a question that ran out of time; raise GhReadError
    otherwise.

    `may_retry` is the caller's own bound on top of the per-read one — the
    sweep spends a per-process budget through it (DRE-4109's second bound,
    because `pr_for` runs once per card and an empty bucket refuses all of
    them). It is asked before each wait and answers False to stop; it may
    print its own reason. A workflow step makes one read per process and
    needs no such bound.

    `log` receives ONE line per retry, naming the command and `attempt N of
    3` — the whole of the visibility the CEO asked for in place of a card. A
    question that ran out of time gets its line on the last attempt too.

    `env` is the environment `gh` runs in — None is the process's own, as
    before. The sweep passes one with `GH_TOKEN` swapped for its pool-selected
    read token (DRE-4282), the same shape `reconcile.gh_dispatch` uses for
    `GH_DISPATCH_TOKEN`; the identity a READ goes out as is nobody's
    concern, so the read seam is where the swap belongs.
    """
    cmd = "gh " + " ".join(args)
    waits = backoff_seconds()
    for attempt in range(1, ATTEMPTS + 1):
        p = _attempt(args, env)
        if p.returncode == 0:
            return p.stdout.strip()
        stderr = p.stderr.strip()
        timed_out = p.returncode == TIMED_OUT
        throttled = not timed_out and is_rate_limit_refusal(stderr)
        retryable = (throttled or timed_out) and attempt < ATTEMPTS
        if retryable and may_retry is not None and not may_retry():
            retryable = False
        wait = waits[min(attempt - 1, len(waits) - 1)]
        if timed_out:
            log(
                f"{LOG_PREFIX} `{cmd}` {stderr} on attempt {attempt} of {ATTEMPTS} — "
                + (f"retrying in {wait:g}s" if retryable else "not asked again")
            )
        if not retryable:
            raise GhReadError(
                f"{cmd} failed rc={p.returncode}: {stderr[:400]}",
                returncode=p.returncode, stderr=stderr, rate_limited=throttled,
            )
        if throttled:
            log(
                f"{LOG_PREFIX} GitHub refused `{cmd}` for rate limit on "
                f"attempt {attempt} of {ATTEMPTS} — retrying in {wait:g}s: "
                f"{stderr[:200]}"
            )
        time.sleep(wait)
    # Unreachable: the final attempt either returns or raises above. Kept so
    # the function has no implicit `return None` for a caller to act on.
    raise GhReadError(f"{cmd} failed: retries exhausted", returncode=1, stderr="",
                      rate_limited=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="gh_read_retry.py",
        description="Run a read-path gh command, retrying a brief rate-limit refusal.",
    )
    parser.add_argument("--out", help="write the answer here instead of stdout (only on success)")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="the gh command, starting with `gh`")
    args = parser.parse_args(argv)
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command or command[0] != "gh":
        print(
            "gh_read_retry.py: the command must start with `gh` — this retries "
            f"the gh CLI's read calls and nothing else (got: {' '.join(command) or 'nothing'})",
            file=sys.stderr,
        )
        return 2
    gh_args = command[1:]
    cmd = "gh " + " ".join(gh_args)

    try:
        answer = read(gh_args, log=_to_stderr)
    except GhReadError as e:
        if e.rate_limited:
            waited = sum(backoff_seconds()[: ATTEMPTS - 1])
            print(
                f"{LOG_PREFIX} GitHub is still refusing `{cmd}` for rate limit after "
                f"{ATTEMPTS} attempts ({waited:g}s of waiting) — the App "
                "installation's hourly quota is empty, not blipping. This is a "
                "throttle on an outside service, not a defect on the branch: "
                "nothing was read, so this step stops here rather than deciding "
                f"on data it does not have. Last answer: {e.stderr[:200]}",
                file=sys.stderr,
            )
            return RATE_LIMITED_EXIT
        if e.returncode == TIMED_OUT:
            print(
                f"{LOG_PREFIX} `{cmd}` {e.stderr}, asked {ATTEMPTS} times at most — "
                "GitHub did not answer, which is an outside service and not a "
                "defect on the branch: nothing was read, so this step stops here "
                "rather than deciding on data it does not have.",
                file=sys.stderr,
            )
            return 1
        print(
            f"{LOG_PREFIX} `{cmd}` failed rc={e.returncode} — not a rate limit, so it "
            f"was not retried: {e.stderr[:400]}",
            file=sys.stderr,
        )
        return 1
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(answer + "\n")
    else:
        sys.stdout.write(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
