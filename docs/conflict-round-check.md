# A repo's quick check for a conflict round — `.github/bureau/conflict-round-check.json`

On 2026-12-14 two DeltaSolv conflict rounds pushed results that their own pull
requests' checks would have caught (as the DeltaSolv Program Manager reported).
PR #315's round pushed a tree that does not compile (TypeScript "Identifier
expected", four modules missing). PR #361's round 2 (`3de909c3`) replaced the
last sentence of #361's own SettingsGroup note with `main`'s new sentence
instead of keeping both, and #361's own guard test went red. Nothing between
"resolved" and "pushed" ran anything.

A product repo can now name **one quick check** that a conflict round's merged
result must pass before it is pushed: a typecheck, a build, or the tests that
cover the files both sides changed. `scripts/conflict_round_check.py` is the
file's only reader (DRE-10809). Its `check` runs the command on the commit
about to be pushed and refuses the push when the command fails.

**Where it runs (DRE-10810).** In a conflict round, `agent-fix.yml` calls
`check` from two places, each after DRE-10750's `conflict_push_guard.py
check` and DRE-10641's `conflict_paths.py guard`, in that order, so a
one-sided merge of a declared file is refused before the check spends a run
on it. The pre-push hook that the step `Refuse a push onto a merged pull
request` writes runs it on the agent's own `git push`, before
`stranded_fix.py guard`. `Push rescue` runs it with `--commit
refs/heads/<branch>` before `push_rescue.py`. When it refuses there, the step
writes `refused=true`, pushes nothing and writes no patch. A refusal posts the
Report's `⛔ Conflict round N refused:` line, which spends none of the five
conflict rounds and counts toward the refusal limit of two. The agent's
conflict-mode instruction (`DECLARED_CHECK_RULE` in `scripts/resolve_fix_pr.sh`)
tells it to push with a 600-second timeout and to amend the merge commit after
a refusal. Fix mode runs none of this. This page is the contract that wiring,
and each repo's declaration, are written to.

## The file

One JSON object at `.github/bureau/conflict-round-check.json` (the module
constant `DECLARATION_PATH`):

| key | | |
|---|---|---|
| `command` | required | A non-empty string: the shell command, run with `bash -c` at the repo root. |
| `note` | optional | A string for people. Ignored. |

Any other key makes the file invalid. A worked example, for a TypeScript repo
that installs with npm:

```json
{
  "command": "set -e; if [ ! -d node_modules ] || git diff --name-only \"$CONFLICT_ROUND_START\" HEAD | grep -qx -e package.json -e package-lock.json; then npm ci --no-audit --no-fund; fi; npx tsc --noEmit",
  "note": "Typecheck the merged tree. npm ci installs exactly the lockfile and never rewrites it."
}
```

The command lives inside the declaration, never in a script file in the tree:
the declaration is read from the base, and a script file would be read from
the branch.

Check a declaration before it reaches `main`:

    python3 .bureau-pipeline/scripts/conflict_round_check.py validate [--repo-root DIR]
    python3 .bureau-pipeline/scripts/conflict_round_check.py validate --run [--files PATH] [--start REV]

`validate` reads the **working tree's** file. It exits 0 for no file or a
valid one, and 1 naming the first thing wrong. `validate --run` refuses a
working tree whose tracked files differ from `HEAD`. Otherwise it runs the
command under the same limit, with `CONFLICT_ROUND_FILES` naming `--files` (an
empty file when none is given) and `CONFLICT_ROUND_START` set to the sha
`--start` names (`HEAD`'s when none is given). It prints
`conflict-round-check: check took <n>s of the 420s limit`. On a failure it also
prints `conflict-round-check: check failed — first failing line: <line>` and
exits 1. When the command was stopped at the limit it prints
`conflict-round-check: check ran past the 420s limit` and exits 1. `validate`
never reads or writes the remembered verdicts.

## The file is read from the base branch

In a conflict round the declaration is read from the **base commit's tree**
(`git show <base-commit>:.github/bureau/conflict-round-check.json`), never from
the pull request's branch. The base commit is the base branch's head DRE-10750
records when the round starts. A branch cannot declare its own check away or
swap in an easier one. A change to the file takes effect for conflict rounds
once it is on the base branch.

- **No file on the base:** `check` exits 0, runs nothing and writes nothing. A
  repo that declares no check is resolved exactly as before.
- **A file that does not parse or breaks the contract** refuses the push
  (`declared-check-unreadable`), naming the file and the first thing wrong. It
  fails closed: a repo that tried to declare a check never has a round pushed
  unchecked.

## What the command is given

- `CONFLICT_ROUND_FILES` — the path of a file listing one repo-relative path
  per line: the paths changed on **both** sides. Those are the paths
  `git diff --name-only <merge base> <start>` and
  `git diff --name-only <merge base> <base-commit>` both print, where
  `<merge base>` is `git merge-base <start> <base-commit>`. The file may be
  empty. A command that runs only the tests covering those files reads it.
- `CONFLICT_ROUND_START` — the full sha of the round's starting head
  (`--start`), the commit the fix job installed dependencies for.

## The limit: 420 seconds

The command runs under `CHECK_LIMIT_SECONDS`, 420 seconds. The hook runs
inside the agent's own `git push`, and the agent's Bash tool stops any one
command at 600 seconds. The merge guard, the merged-pull-request read and the
network push need the rest of those 600 seconds. A command still running at
the limit is stopped with its whole process group and counts as failed
(`limit`).

## Dependencies are installed for the start, not for the merge

The fix job installs a product's dependencies (`Product environment setup
(optional)`, which runs the repo's `.github/bureau/setup.sh` when it exists)
on the pull request's head, **before** the agent merges the base. The merge can
bring in a changed manifest or lockfile that nothing installs. A declared
command that needs dependencies therefore installs them itself when
`git diff --name-only "$CONFLICT_ROUND_START" HEAD` names one of its manifests
or lockfiles, or when they are not installed at all. It installs with a
command that **never rewrites the lockfile** (`npm ci`, `pnpm install
--frozen-lockfile`, `pip install -r` of a pinned file, …): a rewritten tracked
file would leave the next push in the hook refused as
`tracked files differ from HEAD`.

## How `check` judges a push

    python3 .bureau-pipeline/scripts/conflict_round_check.py check \
      --start <sha> --base-commit <sha> --base-ref <name> --refusal-file <path> [--commit <rev>]

It is called from two places in a conflict round: the pre-push hook, on the
agent's own `git push`, with git's pre-push lines on stdin; and the `Push
rescue` step after the agent stops, with `--commit refs/heads/<branch>`. For
each commit the push would put on the remote (a deletion, and a push of the
round's starting head, deliver nothing and pass):

1. **The remembered verdict first**, before anything reads the working tree
   (below).
2. **The commit must be what the working tree holds**, because the command
   runs on the working tree.
   - In the hook, the push is refused (`declared-check-not-checked-out`) when
     the pushed commit is not `HEAD`, or when a tracked file differs from
     `HEAD`. The agent is pushing, so it can put that right and push again.
   - With `--commit` the agent has stopped, and has often left a detached
     `HEAD` or tracked edits behind, so the script checks the commit out
     itself. Tracked edits are moved aside with
     `git stash push --quiet --message bureau-conflict-round-check`, then
     `git checkout --quiet --detach <commit>`, the command, a return to the
     branch `HEAD` was on (or its sha), and `git stash pop --quiet`. Untracked
     files stay where they are throughout. Only when one of those git
     commands fails is the push refused (`declared-check-not-checked-out`,
     with git's first error line).
3. **The command runs** with `bash -c` at the repo root, under the limit.
4. **Every verdict reached by running the command is remembered.**
5. **Fail:** exit 1, the refusal record written (below), and on stderr: that
   this is the pipeline's own guard and not GitHub, and nothing was sent; the
   command, its exit code or the limit, the first failing line and the last
   20 lines of output; and what to do — fix the resolution, stage it, and
   **amend the merge commit** (`git commit --amend --no-edit`). Never an
   ordinary commit on top: DRE-10750's guard refuses one in a conflict round.
   A failure from the runner rather than the resolution (a module that is not
   installed) is fixed there, and the same commit pushed again. Push with the
   Bash tool's `timeout: 600000`, never with `--no-verify`, and push nothing
   when the check cannot be made to pass.
6. **Pass:** exit 0, and the refusal file is left alone. DRE-10750's guard runs
   first in both callers and removes the file when it allows a push, so a
   refusal from an earlier push in the same round does not outlive a later
   push that passes both.

## Remembered verdicts

`.git/bureau-conflict-check.json` (the path
`git rev-parse --git-path bureau-conflict-check.json` prints) maps the pushed
commit's tree id (`git rev-parse <commit>^{tree}`) and the declared command to
the last verdict — `pass`, `fail` or `limit` — with its exit code, its first
failing line and the seconds it took. Each run's verdict replaces the
remembered one for its tree and command.

- **A `pass` is final** for that tree and command, in both callers: exit 0
  without running the command, whatever the working tree holds.
- **A `fail` or `limit` is reused only with `--commit`**, the `Push rescue`
  step. Reusing it does what a fresh failure does: it writes the full refusal
  record (with `commit` the commit judged now, and the rule, reason, first
  failing line and seconds from the remembered verdict), prints the same
  stderr — saying the output is from the earlier run — and exits 1.
- **The hook never reuses a `fail` or `limit`: it runs the command again.**
  The tree id does not cover untracked state such as installed dependencies.
  A failure the runner's environment caused — a dependency that was not
  installed — must clear once the agent fixes the environment and pushes the
  same commit again.

Why the rescue must write the record again: the usual refused round runs as
"the hook refuses the agent's merge, the agent gives up with the failing merge
still on its branch, and `Push rescue` asks again". There DRE-10750's guard
allows that real merge and **deletes the refusal file** the hook wrote. The
record exists for the Report only if this script writes it again, so every
refusal it makes writes the full record. The rescue's own `git push` also runs
the hook, so a verdict the rescue just reached is asked for a second time; a
`pass` is answered from memory there.

## The refusal record and the Report's line

A refusal writes JSON to `--refusal-file`, the file DRE-10750's guard uses
(`conflict-push-refused.json` under `RUNNER_TEMP`):

    {"commit", "rule", "reason", "ordinary": [], "base_ref", "start", "first_line", "seconds"}

These are the keys `conflict_push_guard.py line` reads, plus `first_line` and
`seconds`. `compose_line` prints `reason` verbatim after the commit, so the
Report's one `⛔ Conflict round N refused:` line is composed from it unchanged.
Each rule's `reason` is fixed:

| `rule` | `reason` |
|---|---|
| `declared-check` | ``fails this repo's declared check (exit <n>) — first failing line: `<first_line>` `` |
| `declared-check-limit` | ``ran this repo's declared check past the 420s limit — first failing line: `<first_line>` `` |
| `declared-check-unreadable` | ``was not checked, because `.github/bureau/conflict-round-check.json` on `<base_ref>` cannot be used — first failing line: `<first_line>` `` |
| `declared-check-not-checked-out` | ``was not checked, because it could not be checked out with every tracked file committed — first failing line: `<first_line>` `` |

For `declared-check-unreadable`, `first_line` names the first thing wrong with
the file. For `declared-check-not-checked-out`, in the hook it reads
`the pushed commit is not HEAD` or `tracked files differ from HEAD`; with
`--commit` it is git's first error line. `seconds` is `0` for those two.

**The first failing line** (`first_failing_line(output, returncode)`): ANSI
escape sequences stripped, then the first line matching
`(?i)\b(error|errors|fail|failed|failure)\b`; failing that the last non-empty
line; failing that `exited <n> with no output`. Whitespace is collapsed, each
backtick becomes `'`, and the result is cut to 200 characters. At the limit it
is `ran past the 420s limit`. The same cleaning applies to every `first_line`
in the record.

**A refused round pushes nothing and spends none of the five conflict
rounds.** The Report posts the refusal line instead of a round marker, and it
carries neither `🔀 Conflict resolution` nor the fix loop's marker. It is one
of the refusals DRE-10750 counts toward its hold for a person:
at `conflict_push_guard.REFUSAL_LIMIT` (two) refusal lines on one pull request,
the conflict loop stops and holds (`fix_budget.py`).

## Not the same file as `conflict-paths.json`

`.github/bureau/conflict-paths.json` (DRE-10607,
[`conflict-paths-declaration.md`](conflict-paths-declaration.md)) is a
separate file, for a repo's drawings, generated files and rebuild command. Its
reader refuses unknown keys, so the check is not a key there. A repo may write
either file, both, or neither, following the folder's one-file-per-concern
shape (`merge-recheck.json`, `release.json`, `proof-local.json`).
